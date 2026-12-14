# locustfile.py - Entry point for the OpenGovMail load test
"""
Locust finds the user classes imported here:

- SMTPSender (tag smtp): sends one message per connection on port 587
- IMAPReader (tag imap): a mail app that stays signed in on port 993, with IDLE
- IMAPSignIn (tag signin): signs in and out on port 993, to measure ThunderID
- InboundSender and DeliveryWatcher (tag inbound): mail from other servers on
  port 25, and the time until it's in the recipient's inbox, and any lost
- OutboundSender (tag outbound): mail to remote.test on port 587, through the
  Postfix queue and OpenDKIM, timed until outbound_sink.py has it

Every request is also written to a raw CSV file per process in
LOAD_TEST_RAW_DIR (results/raw by default).

Run it from this folder with `locust -f locustfile.py --host <mail server>`.
README.md describes the settings.
"""
import logging
import sys

from locust import events
from locust.runners import MasterRunner

import config
from imap_tester import IMAPReader, IMAPSignIn
from inbound import DeliveryWatcher, InboundSender
from outbound import OutboundSender
from reporting import RawLog
from smtp_tester import SMTPSender
from user_manager import TestUserManager

__all__ = ["SMTPSender", "IMAPReader", "IMAPSignIn", "InboundSender", "DeliveryWatcher", "OutboundSender"]

logger = logging.getLogger(__name__)


def drop_users_without_tasks(environment):
    """
    With --tags smtp, Locust would still start IMAP users with no tasks left, and
    they would fail. Keep only the user classes that still have a task to run.
    """
    options = environment.parsed_options
    tags = set(options.tags) if options and options.tags else None
    exclude = set(options.exclude_tags) if options and options.exclude_tags else None
    if tags is None and exclude is None:
        return

    def runs(t):
        task_tags = getattr(t, "locust_tag_set", set())
        return (tags is None or task_tags & tags) and not (exclude and task_tags & exclude)

    kept = [uc for uc in environment.user_classes if any(runs(t) for t in uc.tasks)]
    if not kept:
        raise config.ConfigError("No task matches --tags and --exclude-tags. The tags are smtp, imap, signin, inbound and outbound.")
    environment.user_classes = kept


def apply_user_counts(environment):
    """
    With LOAD_TEST_USER_COUNTS, start exactly that many of each user class and
    none of the others. --users must then be the sum of the counts.
    """
    counts = config.user_counts()
    if counts is None:
        return
    by_name = {uc.__name__: uc for uc in environment.user_classes}
    unknown = sorted(set(counts) - set(by_name))
    if unknown:
        raise config.ConfigError(f"LOAD_TEST_USER_COUNTS names {', '.join(unknown)}, which this test doesn't "
                                 f"run. It runs {', '.join(sorted(by_name))}.")
    kept = []
    for name, uc in by_name.items():
        if counts.get(name):
            uc.fixed_count = counts[name]
            kept.append(uc)
    environment.user_classes = kept
    options = environment.parsed_options
    total = sum(counts.values())
    if options and options.num_users and options.num_users != total:
        raise config.ConfigError(f"--users is {options.num_users}, but LOAD_TEST_USER_COUNTS adds up to {total}.")


def start_raw_log(environment):
    """Write every request this process makes to its own raw CSV file."""
    raw = RawLog(config.RAW_DIR)
    environment.events.request.add_listener(raw.on_request)
    environment.events.test_stop.add_listener(raw.flush)
    environment.events.quitting.add_listener(raw.close)
    logger.info("Logging every request to %s", raw.path)


@events.init.add_listener
def check_settings(environment, **_kwargs):
    """Stop at start, before any load is sent, if the test can't produce valid results."""
    try:
        config.check()
        drop_users_without_tasks(environment)
        apply_user_counts(environment)
        # The web UI asks for the host when the test starts, so only check it here
        # when it's already set.
        if environment.host:
            config.mail_host(environment.host)
        elif environment.parsed_options and environment.parsed_options.headless:
            config.mail_host(None)
        # In a distributed run only the workers send mail, so only they need users.
        if not isinstance(environment.runner, MasterRunner):
            if OutboundSender in environment.user_classes:
                config.check_sink()
            users = TestUserManager.load()
            logger.info("Loaded %d test users from %s", len(users), config.USERS_FILE)
            start_raw_log(environment)
    except config.ConfigError as e:
        logger.error("Can't start the load test: %s", e)
        sys.exit(1)
