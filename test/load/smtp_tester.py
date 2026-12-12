# smtp_tester.py - SMTP submission load test
#
# Every reply is checked. A reply other than the expected one, including a rate
# limit (421, 450, 451, 452) or greylisting, is a failure with an error class
# from smtp_replies.py. A load test that counted refusals as successes would
# report capacity the server doesn't have.
import os
import smtplib
import random
from email import encoders
from email.policy import compat32
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from locust import User, between, tag, task

import config
from data_generator import TestDataGenerator
from reporting import timed
from smtp_replies import SMTPFailure, check_refused, expect, failure_from_exception
from user_manager import TestUserManager

# The name the test gives in EHLO. A fixed name avoids a reverse DNS lookup of
# the load generator on every connection, which would add to the measured time.
EHLO_NAME = "loadgen.test"

# SMTP needs CRLF line endings, and sendmail() sends bytes as they are.
CRLF = compat32.clone(linesep="\r\n")


class SMTPLoadTester(User):
    """Sends mail on port 587 with STARTTLS and AUTH, one connection per task."""

    wait_time = between(1, 5)
    weight = 3

    def on_start(self):
        self.mail_host = config.mail_host(self.host)
        self.tls = config.tls_context()
        self.timeout = config.timeout()
        self.data_generator = TestDataGenerator()
        self.user_manager = TestUserManager()
        self.user_account = self.user_manager.get_random_user()

    def _open(self):
        """Connect, STARTTLS and AUTH. Raises on any unexpected reply."""
        server = smtplib.SMTP(
            self.mail_host, config.SMTP_PORT, local_hostname=EHLO_NAME, timeout=self.timeout
        )  # raises SMTPConnectError unless the greeting is 220
        try:
            expect(server.ehlo(), 250)
            server.starttls(context=self.tls)  # raises unless 220; verifies the certificate
            expect(server.ehlo(), 250)
            server.login(self.user_account["username"], self.user_account["password"])
        except BaseException:
            server.close()
            raise
        return server

    def _session(self, name, build_messages):
        """Report the sign-in as "login", then sending and QUIT as name.

        Messages are built before the clock starts, so only server time is measured.
        """
        messages = [
            (msg["From"], msg["To"], msg.as_bytes(policy=CRLF)) for msg in build_messages()
        ]
        server = None
        try:
            with timed(self.environment, "SMTP", "login", failure_from_exception):
                server = self._open()
            with timed(self.environment, "SMTP", name, failure_from_exception) as result:
                for sender, recipient, data in messages:
                    check_refused(server.sendmail(sender, [recipient], data))
                    result["length"] += len(data)
                expect(server.quit(), 221)
                server = None
        except SMTPFailure:
            pass  # already reported
        finally:
            if server is not None:
                server.close()

    def _message(self, content, subtype):
        msg = MIMEText(content["body"], subtype)
        msg["Subject"] = content["subject"]
        msg["From"] = self.user_account["email"]
        msg["To"] = self.user_manager.get_random_user()["email"]
        return msg

    @tag("smtp")
    @task(5)
    def send_plain_text_email(self):
        content = self.data_generator.generate_email_content("plain_text")
        self._session("send_text", lambda: [self._message(content, "plain")])

    @tag("smtp")
    @task(3)
    def send_html_email(self):
        content = self.data_generator.generate_email_content("marketing")
        self._session("send_html", lambda: [self._message(content, "html")])

    @tag("smtp")
    @task(1)
    def send_email_with_attachment(self):
        def build():
            content = self.data_generator.generate_email_content("transactional")
            attachment = self.data_generator.get_random_attachment()
            msg = MIMEMultipart()
            msg["Subject"] = content["subject"]
            msg["From"] = self.user_account["email"]
            msg["To"] = self.user_manager.get_random_user()["email"]
            msg.attach(MIMEText(content["body"], "html"))
            with open(attachment["path"], "rb") as f:
                part = MIMEBase("application", "octet-stream")
                part.set_payload(f.read())
            encoders.encode_base64(part)
            part.add_header(
                "Content-Disposition", "attachment", filename=os.path.basename(attachment["path"])
            )
            msg.attach(part)
            return [msg]

        self._session("send_attachment", build)

    @tag("smtp")
    @task(2)
    def send_bulk_emails(self):
        """Send 5 to 10 messages in one session."""

        def build():
            for i in range(random.randint(5, 10)):
                content = self.data_generator.generate_email_content()
                msg = self._message(content, "plain" if content["type"] == "plain_text" else "html")
                msg.replace_header("Subject", f"Bulk test {i + 1}: {content['subject']}")
                yield msg

        self._session("send_bulk", build)
