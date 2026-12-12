# locustfile.py - Entry point for the OpenGovMail load test
"""
Locust finds the user classes imported here:

- SMTPLoadTester (tag smtp): sends mail on port 587 with STARTTLS and AUTH
- IMAPLoadTester (tag imap): reads mail on port 993 over TLS

Run it from this folder with `locust -f locustfile.py --host <mail server>`.
README.md describes the settings.
"""
import logging
import sys

from locust import events
from locust.runners import MasterRunner

import config
from imap_tester import IMAPLoadTester
from smtp_tester import SMTPLoadTester
from user_manager import TestUserManager

__all__ = ["SMTPLoadTester", "IMAPLoadTester"]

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
        raise config.ConfigError("No task matches --tags and --exclude-tags. The tags are smtp and imap.")
    environment.user_classes = kept


@events.init.add_listener
def check_settings(environment, **_kwargs):
    """Stop at start, before any load is sent, if the test can't produce valid results."""
    try:
        config.check()
        drop_users_without_tasks(environment)
        # The web UI asks for the host when the test starts, so only check it here
        # when it's already set.
        if environment.host:
            config.mail_host(environment.host)
        elif environment.parsed_options and environment.parsed_options.headless:
            config.mail_host(None)
        # In a distributed run only the workers send mail, so only they need users.
        if not isinstance(environment.runner, MasterRunner):
            users = TestUserManager.load()
            logger.info("Loaded %d test users from %s", len(users), config.USERS_FILE)
    except config.ConfigError as e:
        logger.error("Can't start the load test: %s", e)
        sys.exit(1)
