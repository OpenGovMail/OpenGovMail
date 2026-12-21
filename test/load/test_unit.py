# test_unit.py - Unit tests for the load test's own logic. Run: python3 -m unittest -v
import smtplib
import socket
import ssl
import tempfile
import unittest
from email import message_from_bytes, policy
from pathlib import Path

import config
import smtp_replies as r
from provision_users import UsersFile, new_password
from seed_mailboxes import SIZE_MIX, average_size, build_message
from user_manager import load_users


class ClassifyReplyTest(unittest.TestCase):
    def test_postfix_rate_limits(self):
        cases = [
            (421, "4.7.0 mail.example.com Error: too many connections from 12.34.56.78"),
            (450, "4.7.1 Error: too much mail from 12.34.56.78"),
            (450, "4.7.1 Error: too many recipients from 12.34.56.78"),
            (421, "4.7.0 mail.example.com Error: too many new TLS sessions from 12.34.56.78"),
        ]
        for code, text in cases:
            with self.subTest(text=text):
                self.assertEqual(r.classify_reply(code, text), r.RATE_LIMITED)

    def test_rspamd(self):
        self.assertEqual(r.classify_reply(451, "4.7.1 Ratelimit exceeded"), r.RATE_LIMITED)
        self.assertEqual(r.classify_reply(451, b"4.7.1 Try again later"), r.GREYLISTED)
        self.assertEqual(r.classify_reply(450, "4.2.0 Greylisted, see https://example.com"), r.GREYLISTED)

    def test_other_temporary(self):
        for code, text in [
            (421, "4.3.2 Service shutting down"),
            (451, "4.3.0 Error: queue file write error"),
            (452, "4.3.1 Insufficient system storage"),
            (454, "4.7.0 TLS not available due to local problem"),
        ]:
            with self.subTest(code=code):
                self.assertEqual(r.classify_reply(code, text), r.TEMPORARY)

    def test_permanent(self):
        self.assertEqual(r.classify_reply(535, "5.7.8 Error: authentication failed"), r.PERMANENT)
        self.assertEqual(r.classify_reply(550, "5.1.1 User unknown"), r.PERMANENT)
        # A 5xx is permanent even if it mentions a limit.
        self.assertEqual(r.classify_reply(554, "5.7.1 too many recipients"), r.PERMANENT)

    def test_unexpected_success_code_is_protocol(self):
        self.assertEqual(r.classify_reply(250, "OK"), r.PROTOCOL)


class FailureFromExceptionTest(unittest.TestCase):
    def assertClass(self, exc, expected, code=None):
        failure = r.failure_from_exception(exc)
        self.assertEqual(failure.error_class, expected)
        self.assertEqual(failure.code, code)
        self.assertTrue(str(failure).startswith(expected))

    def test_smtplib_reply_errors(self):
        self.assertClass(smtplib.SMTPConnectError(421, b"4.7.0 too many connections"), r.RATE_LIMITED, 421)
        self.assertClass(smtplib.SMTPAuthenticationError(535, b"5.7.8 failed"), r.PERMANENT, 535)
        self.assertClass(smtplib.SMTPSenderRefused(451, b"4.3.0 try later", "a@example.com"), r.TEMPORARY, 451)
        self.assertClass(smtplib.SMTPDataError(452, b"4.3.1 Insufficient system storage"), r.TEMPORARY, 452)
        self.assertClass(
            smtplib.SMTPRecipientsRefused({"b@example.com": (450, b"4.7.1 Try again later")}), r.GREYLISTED, 450
        )

    def test_transport_errors(self):
        self.assertClass(socket.timeout("timed out"), r.TIMEOUT)
        self.assertClass(TimeoutError(), r.TIMEOUT)
        self.assertClass(ssl.SSLCertVerificationError("certificate verify failed"), r.TLS)
        self.assertClass(smtplib.SMTPServerDisconnected("Connection unexpectedly closed"), r.CONNECTION)
        self.assertClass(ConnectionRefusedError(111, "Connection refused"), r.CONNECTION)
        self.assertClass(smtplib.SMTPNotSupportedError("STARTTLS extension not supported"), r.PROTOCOL)

    def test_failure_is_returned_as_is(self):
        failure = r.SMTPFailure(r.PERMANENT, 550, "no")
        self.assertIs(r.failure_from_exception(failure), failure)

    def test_partly_refused_recipients_fail(self):
        r.check_refused({})
        with self.assertRaises(r.SMTPFailure) as cm:
            r.check_refused({"b@example.com": (452, b"4.5.3 Error: too many recipients")})
        self.assertEqual(cm.exception.error_class, r.RATE_LIMITED)

    def test_expect(self):
        r.expect((221, b"2.0.0 Bye"), 221)
        with self.assertRaises(r.SMTPFailure) as cm:
            r.expect((421, b"4.4.2 Timeout exceeded"), 221)
        self.assertEqual(cm.exception.error_class, r.TEMPORARY)


class MailHostTest(unittest.TestCase):
    def test_forms(self):
        for host in ["mail.example.com", "https://mail.example.com", "smtp://mail.example.com:587/",
                     "mail.example.com:993", " mail.example.com/ "]:
            with self.subTest(host=host):
                self.assertEqual(config.mail_host(host), "mail.example.com")

    def test_missing(self):
        for host in [None, "", "  ", "https://"]:
            with self.subTest(host=host), self.assertRaises(config.ConfigError):
                config.mail_host(host)


class LoadUsersTest(unittest.TestCase):
    def write(self, text):
        f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False)
        f.write(text)
        f.close()
        self.addCleanup(Path(f.name).unlink)
        return f.name

    def test_valid(self):
        path = self.write("username,email,password\nu1,u1@example.com,secret\n")
        self.assertEqual(load_users(path), [{"username": "u1", "email": "u1@example.com", "password": "secret"}])

    def test_missing_file_stops(self):
        with self.assertRaisesRegex(config.ConfigError, "No users file"):
            load_users("/nonexistent/users.csv")

    def test_empty_file_stops(self):
        with self.assertRaisesRegex(config.ConfigError, "lists no users"):
            load_users(self.write("username,email,password\n"))

    def test_missing_column_stops(self):
        with self.assertRaisesRegex(config.ConfigError, "missing: password"):
            load_users(self.write("username,email\nu1,u1@example.com\n"))

    def test_blank_password_stops(self):
        with self.assertRaisesRegex(config.ConfigError, "line 2 has no password"):
            load_users(self.write("username,email,password\nu1,u1@example.com,\n"))


class SeedMessageTest(unittest.TestCase):
    def test_same_arguments_same_bytes(self):
        self.assertEqual(build_message(1, "u1@example.com", 7), build_message(1, "u1@example.com", 7))

    def test_attachment_messages_are_repeatable(self):
        # Multipart messages get a MIME boundary, which must come from the seed too.
        index = next(i for i in range(200) if b"attachment-" in build_message(1, "u1@example.com", i))
        self.assertEqual(build_message(1, "u1@example.com", index), build_message(1, "u1@example.com", index))

    def test_different_arguments_differ(self):
        base = build_message(1, "u1@example.com", 7)
        self.assertNotEqual(base, build_message(2, "u1@example.com", 7))
        self.assertNotEqual(base, build_message(1, "u2@example.com", 7))
        self.assertNotEqual(base, build_message(1, "u1@example.com", 8))

    def test_crlf_line_endings(self):
        data = build_message(1, "u1@example.com", 0)
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))

    def test_headers(self):
        msg = message_from_bytes(build_message(3, "u1@example.com", 5), policy=policy.default)
        self.assertEqual(msg["To"], "u1@example.com")
        self.assertEqual(msg["X-Load-Test-Seed"], "3")
        self.assertEqual(msg["Message-ID"], "<seed3.5.u1.example.com@loadgen.test>")

    def test_size_mix(self):
        sizes = [len(build_message(1, "u1@example.com", i)) for i in range(400)]
        small = sum(s < 10_000 for s in sizes)
        medium = sum(30_000 < s < 60_000 for s in sizes)
        large = sum(s > 300_000 for s in sizes)
        self.assertEqual(small + medium + large, 400)
        self.assertAlmostEqual(small / 400, SIZE_MIX[0][0], delta=0.07)
        self.assertAlmostEqual(medium / 400, SIZE_MIX[1][0], delta=0.07)
        self.assertAlmostEqual(sum(sizes) / 400, average_size(), delta=average_size() * 0.35)


class ProvisionTest(unittest.TestCase):
    def test_passwords_are_random_and_mixed(self):
        a, b = new_password(), new_password()
        self.assertNotEqual(a, b)
        self.assertGreaterEqual(len(a), 24)
        for kind in (str.isupper, str.islower, str.isdigit):
            self.assertTrue(any(kind(c) for c in a))

    def test_users_file_keeps_existing_and_is_private(self):
        with tempfile.TemporaryDirectory() as d:
            path = f"{d}/users.csv"
            UsersFile(path).add({"username": "u2", "email": "u2@example.com", "password": "p2"})
            f = UsersFile(path)
            f.add({"username": "u1", "email": "u1@example.com", "password": "p1"})
            self.assertEqual([u["username"] for u in load_users(path)], ["u1", "u2"])
            self.assertEqual(Path(path).stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
