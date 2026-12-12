# imap_tester.py - IMAP load test over TLS on port 993
import imaplib
import socket
import ssl

from locust import User, between, tag, task

import config
from reporting import timed
from user_manager import TestUserManager


class IMAPFailure(Exception):
    """A failed IMAP request, with an error class like SMTP failures have.

    rejected    the server answered NO, for example a failed LOGIN
    protocol    the server answered BAD or something unexpected
    timeout     the server didn't answer within LOAD_TEST_TIMEOUT
    connection  the connection was refused, reset or closed
    tls         the TLS handshake or certificate check failed
    """

    def __init__(self, error_class, detail):
        self.error_class = error_class
        super().__init__(f"{error_class}: {' '.join(str(detail).split())}")


def failure_from_exception(exc):
    if isinstance(exc, IMAPFailure):
        return exc
    if isinstance(exc, imaplib.IMAP4.abort):
        return IMAPFailure("connection", exc)
    if isinstance(exc, imaplib.IMAP4.error):
        # imaplib raises "<CMD> command error: BAD ..." for a BAD reply and
        # "command <CMD> illegal in state ..." for a client mistake. A refused
        # LOGIN (NO) is raised with only the server's text.
        arg = exc.args[0] if exc.args else ""
        text = arg.decode("utf-8", "replace") if isinstance(arg, bytes) else str(exc)
        if "command error" in text or "illegal in state" in text:
            return IMAPFailure("protocol", text)
        return IMAPFailure("rejected", f"LOGIN NO {text}")
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return IMAPFailure("timeout", str(exc) or "no reply in time")
    if isinstance(exc, ssl.SSLError):
        return IMAPFailure("tls", exc)
    if isinstance(exc, OSError):
        return IMAPFailure("connection", exc)
    return IMAPFailure("protocol", f"{type(exc).__name__}: {exc}")


def ok(response, command):
    """Raise IMAPFailure unless an imaplib (type, data) response is OK."""
    typ, data = response
    if typ != "OK":
        detail = b" ".join(d for d in data if isinstance(d, bytes)).decode("utf-8", "replace")
        raise IMAPFailure("rejected" if typ == "NO" else "protocol", f"{command} {typ} {detail}")
    return data


class IMAPLoadTester(User):
    """Reads mail over IMAP on port 993, one connection per task."""

    wait_time = between(2, 8)
    weight = 2

    def on_start(self):
        self.mail_host = config.mail_host(self.host)
        self.tls = config.tls_context()
        self.timeout = config.timeout()
        self.user_account = TestUserManager().get_random_user()

    def _open(self):
        mail = imaplib.IMAP4_SSL(
            self.mail_host, config.IMAP_PORT, ssl_context=self.tls, timeout=self.timeout
        )
        try:
            ok(mail.login(self.user_account["username"], self.user_account["password"]), "LOGIN")
        except BaseException:
            mail.shutdown()
            raise
        return mail

    def _session(self, name, work):
        """Report the connection and LOGIN as "login", then work(mail) and LOGOUT as name."""
        mail = None
        try:
            with timed(self.environment, "IMAP", "login", failure_from_exception):
                mail = self._open()
            with timed(self.environment, "IMAP", name, failure_from_exception) as result:
                result["length"] = work(mail)
                typ, _ = mail.logout()  # also closes the connection
                mail = None
                if typ not in ("BYE", "OK"):
                    raise IMAPFailure("protocol", f"LOGOUT {typ}")
        except IMAPFailure:
            pass  # already reported
        finally:
            if mail is not None:
                try:
                    mail.shutdown()
                except OSError:
                    pass

    @tag("imap")
    @task(5)
    def check_inbox(self):
        def work(mail):
            ok(mail.select("INBOX", readonly=True), "SELECT")
            ids = ok(mail.search(None, "ALL"), "SEARCH")[0].split()
            return len(ids)

        self._session("check_inbox", work)

    @tag("imap")
    @task(3)
    def list_folders(self):
        self._session("list_folders", lambda mail: len(ok(mail.list(), "LIST")))

    @tag("imap")
    @task(2)
    def fetch_recent_messages(self):
        """Fetch the newest 5 messages in the inbox."""

        def work(mail):
            ok(mail.select("INBOX", readonly=True), "SELECT")
            ids = ok(mail.search(None, "ALL"), "SEARCH")[0].split()
            size = 0
            for msg_id in ids[-5:]:
                for part in ok(mail.fetch(msg_id, "(RFC822)"), "FETCH"):
                    if isinstance(part, tuple):
                        size += len(part[1])
            return size

        self._session("fetch_messages", work)
