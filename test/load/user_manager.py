# user_manager.py - The test users, read from users.csv
"""
Users must already exist on the server. The test never invents users: a
missing or empty file stops the test at start.
"""
import csv
import random

import config

REQUIRED_COLUMNS = ("username", "email", "password")


def load_users(path=None):
    """Read and check the users file. Raise config.ConfigError if it can't be used."""
    path = path or config.USERS_FILE
    try:
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
            if missing:
                raise config.ConfigError(
                    f"{path} needs a header row with the columns {', '.join(REQUIRED_COLUMNS)}; "
                    f"missing: {', '.join(missing)}."
                )
            users = []
            for line, row in enumerate(reader, start=2):
                empty = [c for c in REQUIRED_COLUMNS if not (row.get(c) or "").strip()]
                if empty:
                    raise config.ConfigError(f"{path} line {line} has no {', '.join(empty)}.")
                users.append({c: row[c].strip() for c in REQUIRED_COLUMNS})
    except FileNotFoundError:
        raise config.ConfigError(
            f"No users file at {path}. Create the users on the server and list them there, "
            "or point LOAD_TEST_USERS_FILE at the file."
        ) from None
    if not users:
        raise config.ConfigError(f"{path} lists no users.")
    return users


class TestUserManager:
    """The test users. load() must succeed before any Locust user starts."""

    users = []

    @classmethod
    def load(cls, path=None):
        cls.users = load_users(path)
        return cls.users

    def get_random_user(self):
        return random.choice(self.users)
