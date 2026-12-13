# smtp_tester.py - Send sessions: a mail app sending one message on port 587
#
# Every reply is checked. A reply other than the expected one, including a rate
# limit (421, 450, 451, 452) or greylisting, is a failure with an error class
# from smtp_replies.py. A load test that counted refusals as successes would
# report capacity the server doesn't have.
import random
import smtplib
import time
from email.utils import formatdate, make_msgid

from locust import User, constant, tag, task

import config
import messages
from reporting import Schedule, report, timed
from smtp_replies import SMTPFailure, check_refused, expect, failure_from_exception
from user_manager import TestUserManager

# The name the test gives in EHLO. A fixed name avoids a reverse DNS lookup of
# the load generator on every connection, which would add to the measured time.
EHLO_NAME = "loadgen.test"


class SMTPSender(User):
    """
    Sends one message every LOAD_TEST_SEND_INTERVAL seconds, on a fixed schedule.

    Each message is one connection on port 587 to one recipient, as a mail app
    sends it. Locust gets one request per step, connect, starttls, auth and data,
    and send for the whole session including QUIT. A failure is reported on the
    step that failed and on send.
    """

    weight = 3
    wait_time = constant(0)

    def on_start(self):
        self.mail_host = config.mail_host(self.host)
        self.tls = config.tls_context()
        self.timeout = config.timeout()
        self.interval = config.send_interval()
        self.users = TestUserManager()
        self.account = self.users.get_random_user()
        self.rng = random.Random()

    def _message(self, recipient):
        return messages.build(
            self.rng,
            sender=self.account["email"],
            recipient=recipient,
            mix=messages.LOAD_MIX,
            date=formatdate(localtime=False),
            message_id=make_msgid(domain=EHLO_NAME),
        )

    def send_one(self, data, recipient, late):
        """One send session. Steps are reported as they finish."""
        env = self.environment
        ctx = {"user": "SMTPSender", "late_ms": late * 1000}
        started, start = time.time(), time.perf_counter()
        server = None
        try:
            with timed(env, "SMTP", "connect", failure_from_exception, ctx):
                # Connecting in the constructor also gives STARTTLS the hostname to
                # verify. It raises SMTPConnectError unless the greeting is 220.
                server = smtplib.SMTP(self.mail_host, config.SMTP_PORT,
                                      local_hostname=EHLO_NAME, timeout=self.timeout)
            with timed(env, "SMTP", "starttls", failure_from_exception, ctx):
                expect(server.ehlo(), 250)
                server.starttls(context=self.tls)  # raises unless 220; verifies the certificate
                expect(server.ehlo(), 250)
            with timed(env, "SMTP", "auth", failure_from_exception, ctx):
                server.login(self.account["username"], self.account["password"])
            with timed(env, "SMTP", "data", failure_from_exception, ctx) as result:
                check_refused(server.sendmail(self.account["email"], [recipient], data))
                result["length"] = len(data)
            try:
                expect(server.quit(), 221)
            except Exception as e:  # noqa: BLE001 - classified below
                raise failure_from_exception(e) from e
        except SMTPFailure as failure:
            report(env, "SMTP", "send", started, time.perf_counter() - start, failure=failure, context=ctx)
            return False
        finally:
            if server is not None:
                server.close()
        report(env, "SMTP", "send", started, time.perf_counter() - start, length=len(data), context=ctx)
        return True

    @tag("smtp")
    @task
    def send_messages(self):
        # Start each sender at a random point in the first interval, so they don't send together.
        schedule = Schedule(self.rng.uniform(0, self.interval))
        while True:
            recipient = self.users.get_random_user()["email"]
            data = self._message(recipient)  # built before the clock starts
            late = schedule.wait()
            schedule.advance(self.interval)
            self.send_one(data, recipient, late)
