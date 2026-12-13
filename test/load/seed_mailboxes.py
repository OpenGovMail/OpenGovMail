#!/usr/bin/env python3
"""Deliver the same set of messages to every test user's inbox.

Sends --messages messages (200 by default) to each user in users.csv over SMTP
on port 25, as mail from another server would arrive, then waits until IMAP
shows them all. The content and size of each message come from --seed, the
recipient and the message's position, so every run with the same seed
produces the same mailboxes. README.md describes how to use it.

A user whose inbox already holds --messages or more messages is skipped, so a
run can be repeated. An inbox with some messages but fewer than --messages is
reported and left alone, because adding to it would give a different mailbox.

Uses only the Python standard library.
"""
import argparse
import imaplib
import json
import os
import random
import re
import smtplib
import sys
import textwrap
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from email.utils import formatdate

import config
from smtp_replies import (CONNECTION, GREYLISTED, RATE_LIMITED, TEMPORARY, TIMEOUT,
                          SMTPFailure, check_refused, expect, failure_from_exception)
from user_manager import load_users

SMTP_PORT = 25
SENDER = "seed@loadgen.test"   # loadgen.test is a reserved name with no DNS records
EHLO_NAME = "loadgen.test"
RETRYABLE = {RATE_LIMITED, GREYLISTED, TEMPORARY, TIMEOUT, CONNECTION}
ATTEMPTS = 5

# (share, approximate size in bytes, has an attachment). Smaller than the load
# test's traffic mix, so seeding 1000 users stays at a few GB.
SIZE_MIX = ((0.70, 4 * 1024, False), (0.25, 40 * 1024, False), (0.05, 256 * 1024, True))

# Dates count back from here, one message every 3 hours, so they're the same every run.
NEWEST_DATE = datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp()

_WORDS = (
    "account action agenda answer approve budget calendar change contract cost "
    "customer data deadline decision draft estimate feedback figure follow forecast "
    "invoice issue meeting minutes month notes office order plan policy priority "
    "project proposal quarter question release report request review risk schedule "
    "service status summary supplier support team thanks update week"
).split()

_STATUS = re.compile(rb"MESSAGES (\d+)")


def build_message(seed, recipient, index):
    """Message number index (0-based) for recipient. The same arguments give the same bytes."""
    rng = random.Random(f"{seed}:{recipient}:{index}")
    pick, size, attachment = rng.random(), SIZE_MIX[-1][1], SIZE_MIX[-1][2]
    for share, size, attachment in SIZE_MIX:
        if pick < share:
            break
        pick -= share
    text_size = 2 * 1024 if attachment else size
    words, length = [], 0
    while length < text_size:
        word = rng.choice(_WORDS)
        words.append(word)
        length += len(word) + 1

    msg = EmailMessage()
    msg["From"] = SENDER
    msg["To"] = recipient
    msg["Subject"] = " ".join(rng.choices(_WORDS, k=6)).capitalize()
    msg["Date"] = formatdate(NEWEST_DATE - index * 3 * 3600)
    msg["Message-ID"] = f"<seed{seed}.{index}.{recipient.replace('@', '.')}@{EHLO_NAME}>"
    msg["X-Load-Test-Seed"] = str(seed)
    msg.set_content(textwrap.fill(" ".join(words), 72) + "\n")
    if attachment:
        msg.add_attachment(rng.randbytes(size), maintype="application",
                           subtype="octet-stream", filename=f"attachment-{index}.bin")
        # Python picks a random MIME boundary otherwise, which changes the bytes.
        msg.set_boundary(f"seed-boundary-{rng.getrandbits(64):016x}")
    return msg.as_bytes(policy=policy.SMTP)


def average_size():
    """Approximate bytes per message for SIZE_MIX, counting base64 for attachments."""
    return sum(share * (2048 + size * 4 / 3 if att else size) for share, size, att in SIZE_MIX)


def inbox_count(host, user, tls):
    with imaplib.IMAP4_SSL(host, config.IMAP_PORT, ssl_context=tls, timeout=config.timeout()) as imap:
        imap.login(user["username"], user["password"])
        typ, data = imap.status("INBOX", "(MESSAGES)")
        match = _STATUS.search(data[0] or b"") if typ == "OK" and data else None
        if not match:
            raise imaplib.IMAP4.error(f"STATUS INBOX: {typ} {data}")
        return int(match.group(1))


def send_all(host, user, seed, count, tls):
    """Deliver messages 0 to count-1, resuming after the last accepted one on a retryable failure."""
    sent, size, attempt = 0, 0, 0
    while sent < count:
        try:
            with smtplib.SMTP(host, SMTP_PORT, local_hostname=EHLO_NAME, timeout=config.timeout()) as smtp:
                expect(smtp.ehlo(), 250)
                if smtp.has_extn("starttls"):
                    smtp.starttls(context=tls)
                    expect(smtp.ehlo(), 250)
                while sent < count:
                    data = build_message(seed, user["email"], sent)
                    check_refused(smtp.sendmail(SENDER, [user["email"]], data))
                    sent, size = sent + 1, size + len(data)
        except Exception as e:  # noqa: BLE001 - every failure is classified
            if sent >= count:
                break  # only QUIT failed; every message was accepted
            failure = failure_from_exception(e)
            attempt += 1
            if failure.error_class not in RETRYABLE or attempt >= ATTEMPTS:
                raise failure from e
            time.sleep(2 ** attempt)
    return size


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--host", default=os.environ.get("LOCUST_HOST"),
                        help="mail server hostname (default: LOCUST_HOST)")
    parser.add_argument("--messages", type=int, default=200, help="messages per user (default: 200)")
    parser.add_argument("--seed", type=int, default=1, help="seed for the content (default: 1)")
    parser.add_argument("--connections", type=int, default=4, help="users seeded at once (default: 4)")
    parser.add_argument("--wait", type=float, default=600,
                        help="seconds to wait for IMAP to show every message (default: 600)")
    parser.add_argument("--users-file", default=str(config.USERS_FILE),
                        help="users file (default: LOAD_TEST_USERS_FILE or test_data/users.csv)")
    args = parser.parse_args()
    if args.messages < 1 or args.connections < 1:
        parser.error("--messages and --connections must be at least 1")
    try:
        config.check()
        host = config.mail_host(args.host)
        users = load_users(args.users_file)
    except config.ConfigError as e:
        sys.exit(str(e))
    tls = config.tls_context()

    expected = len(users) * args.messages * average_size()
    print(f"{len(users)} users, {args.messages} messages each, seed {args.seed}: "
          f"about {expected / 1024 ** 3:.1f} GiB in all.", flush=True)

    problems = []
    lock = threading.Lock()

    def report(text):
        with lock:
            problems.append(text)

    # 1. Find the inboxes to seed.
    def check(user):
        try:
            n = inbox_count(host, user, tls)
        except (imaplib.IMAP4.error, OSError) as e:
            report(f"{user['username']}: IMAP: {e}")
            return None
        if n >= args.messages:
            return "skip"
        if n > 0:
            report(f"{user['username']}: inbox has {n} messages, fewer than {args.messages}; left alone")
            return None
        return "seed"

    with ThreadPoolExecutor(max_workers=args.connections) as pool:
        states = list(pool.map(check, users))
    to_seed = [u for u, s in zip(users, states) if s == "seed"]
    skipped = states.count("skip")
    print(f"Seeding {len(to_seed)} inboxes; {skipped} already seeded.", flush=True)

    # 2. Deliver.
    started = time.monotonic()
    sizes = []

    def seed(user):
        try:
            size = send_all(host, user, args.seed, args.messages, tls)
        except SMTPFailure as e:
            report(f"{user['username']}: SMTP {e}")
            return None
        with lock:
            sizes.append(size)
            if len(sizes) % 50 == 0:
                print(f"  delivered to {len(sizes)}/{len(to_seed)}", flush=True)
        return user

    with ThreadPoolExecutor(max_workers=args.connections) as pool:
        delivered = [u for u in pool.map(seed, to_seed) if u]
    send_seconds = time.monotonic() - started

    # 3. Wait until IMAP shows every message.
    waiting, deadline = list(delivered), time.monotonic() + args.wait
    while waiting:
        with ThreadPoolExecutor(max_workers=args.connections) as pool:
            counts = list(pool.map(lambda u: _count_or_zero(host, u, tls), waiting))
        waiting = [u for u, n in zip(waiting, counts) if n < args.messages]
        if not waiting or time.monotonic() > deadline:
            break
        print(f"  waiting for {len(waiting)} inboxes", flush=True)
        time.sleep(5)
    for user in waiting:
        report(f"{user['username']}: not every message showed in IMAP within {args.wait:.0f} s")
    wait_seconds = time.monotonic() - started - send_seconds

    summary = {
        "finished": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "host": host,
        "seed": args.seed,
        "messages_per_user": args.messages,
        "users": len(users),
        "seeded": len(delivered) - len(waiting),
        "already_seeded": skipped,
        "problems": len(problems),
        "bytes_sent": sum(sizes),
        "send_seconds": round(send_seconds, 1),
        "wait_seconds": round(wait_seconds, 1),
    }
    results = config.HERE / "results"
    results.mkdir(exist_ok=True)
    out = results / f"seed-{summary['finished'].replace(':', '')}.json"
    out.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    print(f"Saved to {out}")
    if problems:
        print(f"{len(problems)} problems:", file=sys.stderr)
        print("\n".join(f"  {p}" for p in problems[:20]), file=sys.stderr)
    sys.exit(1 if problems else 0)


def _count_or_zero(host, user, tls):
    try:
        return inbox_count(host, user, tls)
    except (imaplib.IMAP4.error, OSError):
        return 0


if __name__ == "__main__":
    main()
