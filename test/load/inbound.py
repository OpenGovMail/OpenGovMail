# inbound.py - Mail from other servers on port 25, and watchers that time its delivery
import itertools
import logging
import random
import smtplib
import time
import uuid
from email.utils import formatdate

import gevent
from locust import User, constant, tag, task

import config
import messages
from delivery import TOKEN_HEADER, Tracker, tokens_in_fetch
from imap_tester import _IMAPUser, close, sign_in
from imap_util import IMAPFailure, failure_from_exception, idle_done, idle_wait, ok
from reporting import Schedule, report, timed
from smtp_replies import SMTPFailure, check_refused, expect
from smtp_replies import failure_from_exception as smtp_failure
from user_manager import TestUserManager

logger = logging.getLogger(__name__)

SMTP_PORT = 25
SENDER = "inbound@loadgen.test"  # loadgen.test is a reserved name with no DNS records
EHLO_NAME = "loadgen.test"
# A watcher renews IDLE this often and fetches anything new. Raven reads the
# message count when IDLE starts, so a message stored between a fetch and the
# next IDLE raises no EXISTS; renewing finds it within this time.
RESYNC_SECONDS = 10

_tracker = None


def get_tracker(environment):
    """The process's one Tracker, with its loss check running."""
    global _tracker
    if _tracker is None:
        def report_delivery(name, started, seconds, failure=None, context=None):
            report(environment, "INBOUND", name, started, seconds, failure=failure,
                   context={"user": "DeliveryWatcher", **(context or {})})

        _tracker = Tracker(report_delivery, config.loss_seconds())
        gevent.spawn(_check_lost, _tracker)
        environment.events.test_stop.add_listener(_log_unresolved)
    return _tracker


def _check_lost(tracker):
    while True:
        gevent.sleep(1)
        tracker.check()


def _log_unresolved(**_):
    if _tracker is not None and _tracker.pending:
        logger.info("%d inbound messages were still on their way when the test stopped; "
                    "they count neither as delivered nor as lost", len(_tracker.pending))


class InboundSender(User):
    """
    Sends mail on port 25 as another mail server would, one message every
    LOAD_TEST_INBOUND_INTERVAL seconds on a fixed schedule.

    Messages come from inbound@loadgen.test without signing in, and carry a
    unique token in an X-Load-Test-Token header. They go to mailboxes that a
    DeliveryWatcher in the same process is watching, so each delivery is timed.
    With no watcher running yet, a message goes to a random test user untimed.
    Locust gets connect, starttls (when the server offers it), data and session.
    """

    weight = 2
    wait_time = constant(0)

    def on_start(self):
        self.mail_host = config.mail_host(self.host)
        self.tls = config.tls_context()
        self.timeout = config.timeout()
        self.interval = config.inbound_interval()
        self.users = TestUserManager()
        self.rng = random.Random()
        self.tracker = get_tracker(self.environment)

    @tag("inbound")
    @task
    def send_inbound(self):
        schedule = Schedule(self.rng.uniform(0, self.interval))
        while True:
            watched = self.tracker.recipients()
            recipient = self.rng.choice(watched) if watched else self.users.get_random_user()["email"]
            token = uuid.uuid4().hex
            data = messages.build(  # built before the clock starts
                self.rng, sender=SENDER, recipient=recipient, mix=messages.LOAD_MIX,
                date=formatdate(), message_id=f"<{token}@{EHLO_NAME}>", headers={TOKEN_HEADER: token},
            )
            late = schedule.wait()
            schedule.advance(self.interval)
            self.send_one(data, recipient, token, late, tracked=bool(watched))

    def send_one(self, data, recipient, token, late, tracked):
        env = self.environment
        ctx = {"user": "InboundSender", "late_ms": late * 1000, "detail": token}
        started, start = time.time(), time.monotonic()
        server = None
        try:
            with timed(env, "INBOUND", "connect", smtp_failure, ctx):
                server = smtplib.SMTP(self.mail_host, SMTP_PORT, local_hostname=EHLO_NAME, timeout=self.timeout)
                expect(server.ehlo(), 250)
            if server.has_extn("starttls"):
                with timed(env, "INBOUND", "starttls", smtp_failure, ctx):
                    server.starttls(context=self.tls)  # verifies the certificate
                    expect(server.ehlo(), 250)
            with timed(env, "INBOUND", "data", smtp_failure, ctx) as result:
                check_refused(server.sendmail(SENDER, [recipient], data))
                result["length"] = len(data)
            if tracked:
                self.tracker.accepted(token, recipient, started, start, late * 1000)
            try:
                expect(server.quit(), 221)
            except Exception as e:  # noqa: BLE001 - classified below
                raise smtp_failure(e) from e
        except SMTPFailure as failure:
            report(env, "INBOUND", "session", started, time.monotonic() - start, failure=failure, context=ctx)
            return
        finally:
            if server is not None:
                server.close()
        report(env, "INBOUND", "session", started, time.monotonic() - start, length=len(data), context=ctx)


class DeliveryWatcher(_IMAPUser):
    """
    Watches one mailbox and records when each inbound message arrives.

    Watcher n takes the nth user in users.csv, so watchers in one process watch
    different mailboxes. It waits in IDLE and fetches the token header of each
    new message as soon as Raven reports it, or polls with NOOP every second if
    the server has no IDLE. The time it saw the message, minus the time its
    session on port 25 started, is reported as delivery.
    """

    weight = 1
    _numbers = itertools.count()

    def on_start(self):
        super().on_start()
        users = TestUserManager.users
        self.account = users[next(DeliveryWatcher._numbers) % len(users)]
        self.tracker = get_tracker(self.environment)
        self.last_uid = None
        self.watching = False

    @tag("inbound")
    @task
    def watch(self):
        while True:
            mail = None
            try:
                mail = self._open()
                self._watch(mail)
            except IMAPFailure:
                pass  # already reported; connect again
            finally:
                if self.watching:
                    self.tracker.unwatch(self.account["email"])
                    self.watching = False
                if mail is not None:
                    close(mail)
            time.sleep(1)

    def _open(self):
        ctx = {"user": "DeliveryWatcher"}
        mail = sign_in(self, ctx)
        try:
            with timed(self.environment, "IMAP", "select", failure_from_exception, ctx):
                ok(mail.select("INBOX"), "SELECT")
                if self.last_uid is None:
                    uids = ok(mail.uid("SEARCH", "ALL"), "UID SEARCH")[0].split()
                    self.last_uid = max((int(u) for u in uids), default=0)
            # Anything that arrived while this watcher was away is found now.
            self._fetch_new(mail, time.monotonic())
        except BaseException:
            close(mail)
            raise
        self.tracker.watch(self.account["email"])
        self.watching = True
        return mail

    def _watch(self, mail):
        idle = "IDLE" in mail.capabilities
        if not idle:
            logger.warning("The server has no IDLE, so %s polls with NOOP every second",
                           self.account["username"])
        while True:
            if idle:
                started, start = time.time(), time.perf_counter()
                try:
                    idle_tag, _, first_new_at = idle_wait(mail, RESYNC_SECONDS, stop_on_new=True)
                except Exception as e:  # noqa: BLE001 - classified and reported here
                    failure = failure_from_exception(e)
                    report(self.environment, "IMAP", "watch", started, time.perf_counter() - start,
                           failure=failure, context={"user": "DeliveryWatcher"})
                    raise failure from e
                seen = first_new_at or time.monotonic()
                with timed(self.environment, "IMAP", "watch", failure_from_exception,
                           {"user": "DeliveryWatcher"}) as result:
                    idle_done(mail, idle_tag)
                    result["length"] = self._fetch_new(mail, seen)
            else:
                time.sleep(1)
                seen = time.monotonic()
                with timed(self.environment, "IMAP", "watch", failure_from_exception,
                           {"user": "DeliveryWatcher"}) as result:
                    ok(mail.noop(), "NOOP")
                    result["length"] = self._fetch_new(mail, seen)

    def _fetch_new(self, mail, seen):
        """Fetch the token of every message above last_uid; each arrived at seen."""
        data = ok(mail.uid("FETCH", f"{self.last_uid + 1}:*",
                           f"(UID BODY.PEEK[HEADER.FIELDS ({TOKEN_HEADER.upper()})])"), "UID FETCH")
        found = tokens_in_fetch(data, self.last_uid)
        for uid, token in found:
            self.last_uid = max(self.last_uid, uid)
            if token:
                self.tracker.arrived(token, uid, seen)
        return len(found)
