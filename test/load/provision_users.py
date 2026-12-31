#!/usr/bin/env python3
"""Create load test users in ThunderID and list them in users.csv.

Creates users <prefix>0001 to <prefix><count> in an organization unit (the
bundled `default` one unless --ou-handle says otherwise), each with a random
password, signing in to ThunderID as Raven's machine-to-machine client
RAVEN_SYSTEM. README.md describes how to use it.

The users file is the record of the passwords, so it's written after every
user. A user already in the file is skipped. A user that exists in ThunderID
but isn't in the file can't be used, because its password is unknown: it's
reported and the script exits with status 1.

Uses only the Python standard library.
"""
import argparse
import base64
import csv
import json
import os
import secrets
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import config
from user_manager import REQUIRED_COLUMNS


class ThunderError(Exception):
    def __init__(self, path, status, body):
        self.status = status
        try:
            self.code = json.loads(body).get("code")
        except (ValueError, AttributeError):
            self.code = None
        super().__init__(f"{path}: HTTP {status} {body.strip()[:300]}")


class Thunder:
    """A minimal ThunderID API client using client credentials."""

    def __init__(self, url, client_id, client_secret, resource, tls):
        self.url = url.rstrip("/")
        self.client_id = client_id
        self.client_secret = client_secret
        self.resource = resource
        self.tls = tls
        self.token = None
        self.lock = threading.Lock()

    def _request(self, path, data=None, form=None, token=None, basic=None):
        req = urllib.request.Request(self.url + path)
        if data is not None:
            req.data = json.dumps(data).encode()
            req.add_header("Content-Type", "application/json")
        if form is not None:
            req.data = urllib.parse.urlencode(form).encode()
        if token:
            req.add_header("Authorization", "Bearer " + token)
        if basic:
            req.add_header("Authorization", "Basic " + base64.b64encode(basic.encode()).decode())
        try:
            with urllib.request.urlopen(req, timeout=config.timeout(), context=self.tls) as r:
                body = r.read()
        except urllib.error.HTTPError as e:
            raise ThunderError(path, e.code, e.read().decode("utf-8", "replace")) from None
        return json.loads(body) if body else {}

    def _new_token(self):
        return self._request("/oauth2/token", basic=f"{self.client_id}:{self.client_secret}", form={
            "grant_type": "client_credentials",
            "resource": self.resource,
            "scope": "system",
        })["access_token"]

    def call(self, path, data=None):
        """Call the API, getting a new token once if the current one has expired."""
        with self.lock:
            if self.token is None:
                self.token = self._new_token()
            token = self.token
        try:
            return self._request(path, data=data, token=token)
        except ThunderError as e:
            if e.status != 401:
                raise
            with self.lock:
                if self.token == token:
                    self.token = self._new_token()
                token = self.token
            return self._request(path, data=data, token=token)

    def ou_id(self, handle):
        offset = 0
        while True:
            page = self.call(f"/organization-units?limit=100&offset={offset}")
            units = page.get("organizationUnits") or []
            for unit in units:
                if unit.get("handle") == handle:
                    return unit["id"]
            offset += len(units)
            if not units or offset >= page.get("totalResults", offset):
                raise SystemExit(f"ThunderID has no organization unit with the handle {handle!r}.")


def new_password():
    # 24 random URL-safe characters, plus one of each class that common
    # password policies ask for.
    return secrets.token_urlsafe(18) + "Aa1!"


class UsersFile:
    """users.csv, rewritten atomically after each new user so no password is lost."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.users = {}
        if os.path.exists(path):
            with open(path, newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
                if missing:
                    raise SystemExit(f"{path} exists but has no {', '.join(missing)} column. Move it away first.")
                for row in reader:
                    self.users[row["username"]] = {c: row[c] for c in REQUIRED_COLUMNS}

    def add(self, user):
        with self.lock:
            self.users[user["username"]] = user
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            tmp = f"{self.path}.tmp"
            with open(tmp, "w", newline="", encoding="utf-8") as f:
                os.chmod(tmp, 0o600)
                writer = csv.DictWriter(f, fieldnames=REQUIRED_COLUMNS)
                writer.writeheader()
                writer.writerows(self.users[name] for name in sorted(self.users))
            os.replace(tmp, self.path)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--count", type=int, required=True, help="number of users, at least 1")
    parser.add_argument("--domain", required=True, help="mail domain of the addresses, such as example.com")
    parser.add_argument("--thunder-url", help="ThunderID's address (default: https://<domain>:8090)")
    parser.add_argument("--prefix", default="loadtest", help="username prefix (default: loadtest)")
    parser.add_argument("--ou-handle", default="default", help="organization unit handle (default: default)")
    parser.add_argument("--resource", default="https://localhost:8090/mcp",
                        help="resource server to ask for a token (default: the bundled ThunderID's)")
    parser.add_argument("--workers", type=int, default=4, help="users created at once (default: 4)")
    parser.add_argument("--output", default=str(config.USERS_FILE),
                        help="users file (default: LOAD_TEST_USERS_FILE or test_data/users.csv)")
    args = parser.parse_args()
    if args.count < 1 or args.workers < 1:
        parser.error("--count and --workers must be at least 1")

    secret = os.environ.get("LOAD_TEST_THUNDER_CLIENT_SECRET")
    if not secret:
        sys.exit("Set LOAD_TEST_THUNDER_CLIENT_SECRET to the RAVEN_SYSTEM client secret "
                 "(global.ravenIdp.clientSecret).")
    try:
        config.check()
    except config.ConfigError as e:
        sys.exit(str(e))

    thunder = Thunder(args.thunder_url or f"https://{args.domain}:8090",
                      "RAVEN_SYSTEM", secret, args.resource, config.tls_context())
    users_file = UsersFile(args.output)
    try:
        ou = thunder.ou_id(args.ou_handle)  # also checks the client secret
    except (ThunderError, OSError) as e:
        sys.exit(f"Can't use ThunderID at {thunder.url}: {e}")
    width = max(4, len(str(args.count)))
    wanted = [f"{args.prefix}{i:0{width}d}" for i in range(1, args.count + 1)]
    todo = [name for name in wanted if name not in users_file.users]
    print(f"{len(wanted) - len(todo)} of {len(wanted)} users are already in {args.output}; "
          f"creating {len(todo)} in organization unit {args.ou_handle!r}.", flush=True)

    conflicts, errors = [], []

    def create(name):
        user = {"username": name, "email": f"{name}@{args.domain}", "password": new_password()}
        try:
            thunder.call("/users", data={"ouId": ou, "type": "Person", "attributes": dict(user)})
        except ThunderError as e:
            (conflicts if e.status == 409 else errors).append(f"{name}: {e}")
            return
        except OSError as e:
            errors.append(f"{name}: {e}")
            return
        users_file.add(user)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for done, _ in enumerate(pool.map(create, todo), start=1):
            if done % 100 == 0:
                print(f"  {done}/{len(todo)}", flush=True)

    ready = sum(1 for name in wanted if name in users_file.users)
    print(f"{ready} of {len(wanted)} users are ready in {args.output}.")
    if conflicts:
        print(f"{len(conflicts)} users exist in ThunderID but aren't in {args.output}, so their "
              "passwords are unknown. Delete them in ThunderID, or use another --prefix:", file=sys.stderr)
        print("\n".join(f"  {c}" for c in conflicts[:10]), file=sys.stderr)
    if errors:
        print(f"{len(errors)} users couldn't be created:", file=sys.stderr)
        print("\n".join(f"  {e}" for e in errors[:10]), file=sys.stderr)
    sys.exit(1 if conflicts or errors else 0)


if __name__ == "__main__":
    main()
