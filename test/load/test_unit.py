# test_unit.py - Unit tests for the load test's own logic. Run: python3 -m unittest -v
import smtplib
import socket
import ssl
import csv
import os
import random
import tempfile
import time
import unittest
from unittest import mock
from email import message_from_bytes, policy
from pathlib import Path

import config
import messages
import smtp_replies as r
from delivery import DUPLICATE, LOST, Tracker, tokens_in_fetch
from imap_util import fetched_uids, folder_names, idle_wait, quote
from reporting import RAW_COLUMNS, RawLog, Schedule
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


class IdleWaitTest(unittest.TestCase):
    def test_quiet_mailbox_outlasts_the_reply_timeout(self):
        try:
            import gevent
        except ImportError:
            self.skipTest("gevent isn't installed")

        class Sock:
            timeout = 0.05   # the reply timeout, shorter than the IDLE

            def gettimeout(self):
                return self.timeout

            def settimeout(self, value):
                self.timeout = value

        class Mail:
            sock = Sock()
            lines = [b"+ idling\r\n"]

            def _new_tag(self):
                return b"A1"

            def send(self, data):
                pass

            def readline(self):
                if self.lines:
                    return self.lines.pop(0)
                if self.sock.timeout is not None:
                    raise socket.timeout("The read operation timed out")
                gevent.sleep(1)   # a quiet mailbox
                return b""

        mail = Mail()
        self.assertEqual(idle_wait(mail, 0.2), (b"A1", 0, None))
        self.assertEqual(mail.sock.timeout, 0.05)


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


class LoadMixTest(unittest.TestCase):
    def test_load_mix_sizes(self):
        rng = random.Random(5)
        sizes = [len(messages.build(rng, sender="a@example.com", recipient="b@example.com",
                                    mix=messages.LOAD_MIX, date="Mon, 1 Dec 2026 00:00:00 +0000",
                                    message_id="<x@loadgen.test>")) for _ in range(300)]
        big = [s for s in sizes if s > 1_300_000]
        self.assertTrue(all(s < 1_500_000 for s in big))
        self.assertAlmostEqual(len(big) / 300, 0.05, delta=0.04)
        self.assertAlmostEqual(sum(s < 10_000 for s in sizes) / 300, 0.70, delta=0.08)

    def test_pick_covers_the_mix(self):
        self.assertEqual(messages.pick(random.Random(1), ((1.0, 10, False),)), (10, False))


class ScheduleTest(unittest.TestCase):
    def test_on_time_and_late(self):
        s = Schedule(0.05)
        self.assertLess(s.wait(), 0.02)  # sleeps until the start; only sleep overshoot counts
        s.advance(0.01)
        time.sleep(0.05)  # the previous request ran long
        self.assertGreaterEqual(s.wait(), 0.03)

    def test_schedule_does_not_drift_with_slow_requests(self):
        s = Schedule(0)
        start = s.next
        for _ in range(3):
            s.wait()
            s.advance(0.01)
            time.sleep(0.02)
        self.assertAlmostEqual(s.next - start, 0.03, places=6)


class RawLogTest(unittest.TestCase):
    def test_rows(self):
        with tempfile.TemporaryDirectory() as d:
            log = RawLog(d)
            log.on_request("SMTP", "send", 12.3456, 4096, None,
                           {"started": 1700000000.5, "user": "SMTPSender", "late_ms": 2.5})
            failure = r.SMTPFailure(r.RATE_LIMITED, 421, "4.7.0 too many connections")
            log.on_request("SMTP", "connect", 3.0, 0, failure,
                           {"started": 1700000001.0, "user": "SMTPSender", "error_class": failure.error_class})
            log.on_request("INBOUND", "delivery", 800.0, 0, None,
                           {"started": 1700000002.0, "user": "DeliveryWatcher", "detail": "abc123"})
            log.close()
            with open(log.path, newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(tuple(rows[0]), RAW_COLUMNS)
            self.assertEqual(rows[0]["response_ms"], "12.346")
            self.assertEqual(rows[0]["late_ms"], "2.500")
            self.assertEqual((rows[0]["ok"], rows[0]["bytes"]), ("1", "4096"))
            self.assertEqual((rows[1]["ok"], rows[1]["error_class"]), ("0", "rate_limited"))
            self.assertEqual((rows[0]["detail"], rows[2]["detail"]), ("", "abc123"))
            self.assertTrue(os.path.basename(log.path).startswith("requests-"))


class IMAPParseTest(unittest.TestCase):
    def test_folder_names(self):
        data = [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren) "/" Archive',
                b'(\\Noselect \\HasChildren) "/" "Lists"', b'() "/" "Sent Items"',
                (b'() "/" {9}', b"My Folder")]
        self.assertEqual(folder_names(data), ["INBOX", "Archive", "Sent Items", "My Folder"])

    def test_fetched_uids(self):
        data = [(b"1 (UID 41 FLAGS () BODY[HEADER.FIELDS (SUBJECT)] {9}", b"Subject\r\n"), b")",
                (b"2 (UID 42 FLAGS (\\Seen) BODY[...] {3}", b"abc"), b")",
                (b"2 (UID 42 FLAGS (\\Seen) BODY[...] {3}", b"abc"), b")"]
        self.assertEqual(fetched_uids(data), [b"41", b"42"])

    def test_quote(self):
        self.assertEqual(quote('Sent "x"'), '"Sent \\"x\\""')


class DeliveryTest(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.reports = []
        self.tracker = Tracker(lambda name, started, seconds, failure=None, context=None:
                               self.reports.append((name, seconds, failure, context)),
                               loss_seconds=60, clock=lambda: self.now)

    def test_tokens_in_fetch(self):
        data = [(b"7 (UID 41 BODY[HEADER.FIELDS (X-LOAD-TEST-TOKEN)] {50}",
                 b"X-Load-Test-Token: 0123abcd\r\n\r\n"), b")",
                (b"8 (UID 42 BODY[HEADER.FIELDS (X-LOAD-TEST-TOKEN)] {2}", b"\r\n"), b")"]
        self.assertEqual(tokens_in_fetch(data, 40), [(41, "0123abcd"), (42, None)])
        # "43:*" returns the newest message even when its UID is 42.
        self.assertEqual(tokens_in_fetch(data, 42), [])

    def test_delivery_time_counts_from_the_send(self):
        self.tracker.watch("a@example.com")
        self.assertEqual(self.tracker.recipients(), ["a@example.com"])
        self.tracker.accepted("t1", "a@example.com", 1700000000.0, 1000.0, 5.0)
        self.tracker.arrived("t1", 41, 1001.25)
        name, seconds, failure, context = self.reports[0]
        self.assertEqual((name, seconds, failure), ("delivery", 1.25, None))
        self.assertEqual(context, {"late_ms": 5.0, "detail": "t1"})
        self.tracker.unwatch("a@example.com")
        self.assertEqual(self.tracker.recipients(), [])

    def test_lost_after_loss_seconds(self):
        self.tracker.accepted("t1", "a@example.com", 1700000000.0, 1000.0, 0.0)
        self.now = 1060.0
        self.tracker.check()
        self.assertEqual(self.reports, [])
        self.now = 1060.5
        self.tracker.check()
        self.assertEqual(self.reports[0][2].error_class, LOST)
        self.tracker.arrived("t1", 41, 1061.0)  # too late: it already counted as lost
        self.assertEqual(len(self.reports), 1)

    def test_duplicates(self):
        self.tracker.accepted("t1", "a@example.com", 1700000000.0, 1000.0, 0.0)
        self.tracker.arrived("t1", 41, 1001.0)
        self.tracker.arrived("t1", 41, 1001.5)  # a second watcher on the same mailbox
        self.assertEqual(len(self.reports), 1)
        self.tracker.arrived("t1", 44, 1002.0)  # stored twice
        self.assertEqual(self.reports[1][2].error_class, DUPLICATE)

    def test_unknown_tokens_are_ignored(self):
        self.tracker.arrived("from-another-process", 41, 1001.0)
        self.assertEqual(self.reports, [])


class SessionSettingsTest(unittest.TestCase):
    def test_defaults(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(config.send_interval(), 60.0)
            self.assertEqual(config.think_time(), (30.0, 90.0))
            self.assertEqual(config.session_minutes(), 15.0)
            self.assertEqual(config.signin_interval(), 10.0)
            self.assertEqual(config.inbound_interval(), 60.0)
            self.assertEqual(config.loss_seconds(), 60.0)

    def test_bad_values_stop(self):
        for env in ({"LOAD_TEST_SEND_INTERVAL": "0"}, {"LOAD_TEST_THINK_MIN": "fast"},
                    {"LOAD_TEST_THINK_MIN": "50", "LOAD_TEST_THINK_MAX": "10"},
                    {"LOAD_TEST_LOSS_SECONDS": "-1"}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True):
                with self.assertRaises(config.ConfigError):
                    config.check()


if __name__ == "__main__":
    unittest.main()
