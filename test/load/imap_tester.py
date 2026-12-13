# imap_tester.py - Read and sign-in sessions over IMAP on port 993
import imaplib
import logging
import random
import time

from locust import User, constant, tag, task

import config
import messages
from imap_util import (IMAPFailure, failure_from_exception, fetched_uids, folder_names,
                       idle_done, idle_wait, literal_bytes, ok, quote)
from reporting import Schedule, timed
from user_manager import TestUserManager

logger = logging.getLogger(__name__)

# What a mail app does after each think time, and how often. Change them here;
# README.md lists them.
READ_ACTIONS = {
    "fetch_headers": 40,  # headers of the newest NEWEST messages
    "fetch_body": 20,     # one whole message from the newest BODY_FROM
    "status": 15,         # STATUS of every folder
    "list": 10,           # LIST of every folder
    "search": 5,          # SEARCH SUBJECT for a word
    "flag": 7,            # set or clear \Seen or \Flagged on one message
    "move": 3,            # move one message to ARCHIVE
}
NEWEST = 20
BODY_FROM = 50
ARCHIVE = "Archive"
HEADER_ITEMS = "(UID FLAGS RFC822.SIZE BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE MESSAGE-ID)])"
FLAG_CHANGES = (("+FLAGS", r"(\Seen)"), ("-FLAGS", r"(\Seen)"), ("+FLAGS", r"(\Flagged)"), ("-FLAGS", r"(\Flagged)"))


def sign_in(user, ctx):
    """Connect over TLS and LOGIN, reported as connect and login. Returns the connection."""
    env = user.environment
    with timed(env, "IMAP", "connect", failure_from_exception, ctx):
        mail = imaplib.IMAP4_SSL(user.mail_host, config.IMAP_PORT, ssl_context=user.tls, timeout=user.timeout)
    try:
        with timed(env, "IMAP", "login", failure_from_exception, ctx):
            ok(mail.login(user.account["username"], user.account["password"]), "LOGIN")
    except BaseException:
        close(mail)
        raise
    return mail


def sign_out(user, mail, ctx):
    with timed(user.environment, "IMAP", "logout", failure_from_exception, ctx):
        typ, _ = mail.logout()  # also closes the connection
        if typ not in ("BYE", "OK"):
            raise IMAPFailure("protocol", f"LOGOUT {typ}")


def close(mail):
    try:
        mail.shutdown()
    except OSError:
        pass


class _IMAPUser(User):
    abstract = True
    wait_time = constant(0)

    def on_start(self):
        self.mail_host = config.mail_host(self.host)
        self.tls = config.tls_context()
        self.timeout = config.timeout()
        self.account = TestUserManager().get_random_user()
        self.rng = random.Random()


class IMAPReader(_IMAPUser):
    """
    A mail app that stays signed in.

    It signs in, lists the folders and opens the inbox, then waits in IDLE for
    LOAD_TEST_THINK_MIN to LOAD_TEST_THINK_MAX seconds between actions chosen
    from READ_ACTIONS. When IDLE reports new mail, it fetches the new headers.
    After about LOAD_TEST_SESSION_MINUTES it signs out, and signs back in after
    one more think time. Action times follow a schedule, so a slow server makes
    them late instead of fewer.
    """

    weight = 2

    def on_start(self):
        super().on_start()
        self.think = config.think_time()
        self.session_seconds = config.session_minutes() * 60
        self.archive = False
        self.mail = None
        self.uids = []
        self.folders = ["INBOX"]

    def _think(self):
        return self.rng.uniform(*self.think)

    @tag("imap")
    @task
    def read_mail(self):
        schedule = Schedule(self.rng.uniform(0, self.think[1]))
        while True:
            late = schedule.wait()
            try:
                self._session(schedule, late)
            except IMAPFailure:
                pass  # already reported; sign in again at the next scheduled time
            finally:
                if self.mail is not None:
                    close(self.mail)
                    self.mail = None
            schedule.advance(self._think())

    def _ctx(self, late):
        return {"user": "IMAPReader", "late_ms": late * 1000}

    def _session(self, schedule, late):
        ctx = self._ctx(late)
        self.mail = mail = sign_in(self, ctx)
        self._list(mail, ctx)
        self._prepare_archive(mail)
        with timed(self.environment, "IMAP", "select", failure_from_exception, ctx) as result:
            ok(mail.select("INBOX"), "SELECT")
            self.uids = ok(mail.uid("SEARCH", "ALL"), "UID SEARCH")[0].split()
            result["length"] = len(self.uids)

        ends = time.monotonic() + self.rng.expovariate(1 / self.session_seconds)
        names, weights = list(READ_ACTIONS), list(READ_ACTIONS.values())
        while time.monotonic() < ends:
            schedule.advance(self._think())
            new = self._idle(mail, schedule.remaining(), ctx)
            ctx = self._ctx(max(0.0, -schedule.remaining()))
            if new:
                self._fetch_new(mail, ctx)
            getattr(self, "_" + self.rng.choices(names, weights)[0])(mail, ctx)
        sign_out(self, mail, ctx)
        self.mail = None

    def _idle(self, mail, seconds, ctx):
        """IDLE until the next action. Only DONE until the server's OK is timed, as idle."""
        if seconds < 1:
            return 0  # running late: go straight to the next action
        try:
            idle_tag, new, _ = idle_wait(mail, seconds)
        except Exception as e:  # noqa: BLE001 - classified and reported below
            failure = failure_from_exception(e)
            with timed(self.environment, "IMAP", "idle", failure_from_exception, ctx):
                raise failure from e
        with timed(self.environment, "IMAP", "idle", failure_from_exception, ctx):
            idle_done(mail, idle_tag)
        return new

    def _prepare_archive(self, mail):
        """Create the folder that moves go to, once, without timing it."""
        if self.archive:
            return
        if ARCHIVE not in self.folders:
            try:
                ok(mail.create(quote(ARCHIVE)), "CREATE")
                self.folders.append(ARCHIVE)
            except (IMAPFailure, imaplib.IMAP4.error) as e:
                if "ALREADYEXISTS" not in str(e).upper():
                    logger.warning("Can't create %s for %s, so it won't move messages: %s",
                                   ARCHIVE, self.account["username"], e)
                    return
        self.archive = True

    def _newest(self, count):
        return self.uids[-count:]

    def _fetch_new(self, mail, ctx):
        last = self.uids[-1].decode() if self.uids else "0"
        with timed(self.environment, "IMAP", "fetch_new", failure_from_exception, ctx) as result:
            data = ok(mail.uid("FETCH", f"{int(last) + 1}:*", HEADER_ITEMS), "UID FETCH")
            result["length"] = literal_bytes(data)
        self.uids.extend(u for u in fetched_uids(data) if u not in self.uids)

    def _fetch_headers(self, mail, ctx):
        newest = self._newest(NEWEST)
        if not newest:
            return self._list(mail, ctx)
        with timed(self.environment, "IMAP", "fetch_headers", failure_from_exception, ctx) as result:
            data = ok(mail.uid("FETCH", b",".join(newest).decode(), HEADER_ITEMS), "UID FETCH")
            result["length"] = literal_bytes(data)

    def _fetch_body(self, mail, ctx):
        newest = self._newest(BODY_FROM)
        if not newest:
            return self._list(mail, ctx)
        uid = self.rng.choice(newest).decode()
        with timed(self.environment, "IMAP", "fetch_body", failure_from_exception, ctx) as result:
            data = ok(mail.uid("FETCH", uid, "(UID BODY.PEEK[])"), "UID FETCH")
            result["length"] = literal_bytes(data)

    def _status(self, mail, ctx):
        with timed(self.environment, "IMAP", "status", failure_from_exception, ctx) as result:
            for folder in self.folders:
                ok(mail.status(quote(folder), "(MESSAGES UNSEEN UIDNEXT)"), "STATUS")
            result["length"] = len(self.folders)

    def _list(self, mail, ctx):
        with timed(self.environment, "IMAP", "list", failure_from_exception, ctx) as result:
            self.folders = folder_names(ok(mail.list(), "LIST")) or ["INBOX"]
            result["length"] = len(self.folders)

    def _search(self, mail, ctx):
        word = self.rng.choice(messages.WORDS)
        with timed(self.environment, "IMAP", "search", failure_from_exception, ctx) as result:
            data = ok(mail.uid("SEARCH", "SUBJECT", quote(word)), "UID SEARCH")
            result["length"] = len(data[0].split()) if data and data[0] else 0

    def _flag(self, mail, ctx):
        newest = self._newest(BODY_FROM)
        if not newest:
            return self._list(mail, ctx)
        uid = self.rng.choice(newest).decode()
        op, flags = self.rng.choice(FLAG_CHANGES)
        with timed(self.environment, "IMAP", "flag", failure_from_exception, ctx):
            ok(mail.uid("STORE", uid, op, flags), "UID STORE")

    def _move(self, mail, ctx):
        """Raven has no MOVE, so do what mail apps do without it: COPY, mark \\Deleted, UID EXPUNGE."""
        newest = self._newest(BODY_FROM)
        if not self.archive or not newest:
            return self._flag(mail, ctx)
        uid = self.rng.choice(newest)
        with timed(self.environment, "IMAP", "move", failure_from_exception, ctx):
            ok(mail.uid("COPY", uid.decode(), quote(ARCHIVE)), "UID COPY")
            ok(mail.uid("STORE", uid.decode(), "+FLAGS.SILENT", r"(\Deleted)"), "UID STORE")
            ok(mail.xatom("UID", "EXPUNGE", uid.decode()), "UID EXPUNGE")
        self.uids.remove(uid)


class IMAPSignIn(_IMAPUser):
    """
    Signs in and out every LOAD_TEST_SIGNIN_INTERVAL seconds, on a fixed schedule.

    Each sign-in checks the password with ThunderID, so this measures ThunderID
    behind Raven on its own.
    """

    weight = 1

    @tag("signin")
    @task
    def sign_in_repeatedly(self):
        interval = config.signin_interval()
        schedule = Schedule(self.rng.uniform(0, interval))
        while True:
            late = schedule.wait()
            schedule.advance(interval)
            ctx = {"user": "IMAPSignIn", "late_ms": late * 1000}
            try:
                mail = sign_in(self, ctx)
            except IMAPFailure:
                continue
            try:
                sign_out(self, mail, ctx)
            except IMAPFailure:
                close(mail)
