"""Mail client for the restore test in CI (.github/workflows/chart-install.yml).

Runs in the mail-client pod of test/install/restore-test.yaml:

  create-user           creates the test user in ThunderID, which gives it a mailbox
  send                  delivers a message with an attachment to it through Postfix
  fetch <message-id>    signs in to Raven over IMAPS and reads the message back

send and fetch print the same JSON summary of the message, so the workflow can
compare what it sent, what Raven stored before the backup and what it has after
the restore. Everything else goes to stderr.
"""

import base64
import hashlib
import imaplib
import json
import os
import smtplib
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

NS = os.environ.get("NAMESPACE", "opengovmail")
DOMAIN = os.environ.get("DOMAIN", "example.com")
THUNDER_URL = f"https://thunder-lb.{NS}.svc.cluster.local:8090"
POSTFIX = f"postfix.{NS}.svc.cluster.local"
RAVEN = f"raven.{NS}.svc.cluster.local"

USERNAME = "restore-test"
ADDRESS = f"{USERNAME}@{DOMAIN}"
PASSWORD = "Restore-test-1-password"
SUBJECT = "Restore test"
TEXT = "This message must survive a backup and a restore.\n"
FILENAME = "restore-test.bin"

# The chart's certificates come from a self-signed issuer in CI.
INSECURE = ssl._create_unverified_context()


def log(*args):
    print(*args, file=sys.stderr, flush=True)


def thunder(path, token=None, data=None, form=None, basic=None):
    req = urllib.request.Request(THUNDER_URL + path)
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
        with urllib.request.urlopen(req, timeout=30, context=INSECURE) as r:
            body = r.read()
    except urllib.error.HTTPError as e:
        sys.exit(f"{path}: {e.code} {e.read().decode()}")
    return json.loads(body) if body else {}


def create_user():
    # Authenticate as Raven's machine-to-machine client, the same way the chart's
    # OIDC registration jobs do. test/install/values.yaml sets its secret.
    token = thunder("/oauth2/token", basic="RAVEN_SYSTEM:ci", form={
        "grant_type": "client_credentials",
        "resource": "https://localhost:8090/mcp",
        "scope": "system",
    })["access_token"]
    ous = thunder("/organization-units?limit=100", token)["organizationUnits"]
    ou = next(o["id"] for o in ous if o.get("handle") == "default")
    user = thunder("/users", token, data={
        "ouId": ou,
        "type": "Person",
        "attributes": {"username": USERNAME, "email": ADDRESS, "password": PASSWORD},
    })
    log(f"created user {ADDRESS} ({user.get('id')})")


def summary(msg):
    """The parts of a message that a restore must keep, as JSON-friendly values."""
    attachments = [
        {"filename": part.get_filename(),
         "sha256": hashlib.sha256(part.get_payload(decode=True)).hexdigest()}
        for part in msg.iter_attachments()
    ]
    body = msg.get_body(preferencelist=("plain",))
    return {
        "message-id": msg["Message-ID"],
        "subject": msg["Subject"],
        "from": msg["From"],
        "to": msg["To"],
        "date": msg["Date"],
        "text": body.get_content() if body else None,
        "attachments": attachments,
    }


def send():
    msg = EmailMessage()
    msg["From"] = "sender@example.net"
    msg["To"] = ADDRESS
    msg["Subject"] = SUBJECT
    msg["Date"] = formatdate()
    msg["Message-ID"] = make_msgid(domain="example.net")
    msg.set_content(TEXT)
    # Raven keeps every attachment in its SeaweedFS bucket, so the restore must
    # bring back the bucket as well as the database.
    msg.add_attachment(os.urandom(64 * 1024), maintype="application",
                       subtype="octet-stream", filename=FILENAME)
    with smtplib.SMTP(POSTFIX, 25, timeout=60) as smtp:
        smtp.send_message(msg)
    log(f"sent {msg['Message-ID']} to {ADDRESS}")
    print(json.dumps(summary(message_from_bytes(msg.as_bytes(), policy=policy.default)), indent=2))


def fetch(message_id, timeout=180):
    deadline = time.monotonic() + timeout
    while True:
        try:
            with imaplib.IMAP4_SSL(RAVEN, 993, ssl_context=INSECURE, timeout=60) as imap:
                imap.login(ADDRESS, PASSWORD)
                imap.select("INBOX")
                _, data = imap.fetch("1:*", "(BODY.PEEK[])")
                for item in data:
                    if not isinstance(item, tuple):
                        continue
                    msg = message_from_bytes(item[1], policy=policy.default)
                    if msg["Message-ID"] == message_id:
                        print(json.dumps(summary(msg), indent=2))
                        return
                log(f"{message_id} isn't in the INBOX of {ADDRESS} yet")
        except (imaplib.IMAP4.error, OSError) as e:
            log(f"IMAP: {e}")
        if time.monotonic() > deadline:
            sys.exit(f"{message_id} never arrived in the INBOX of {ADDRESS}")
        time.sleep(5)


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "create-user":
        create_user()
    elif command == "send":
        send()
    elif command == "fetch" and len(sys.argv) == 3:
        fetch(sys.argv[2])
    else:
        sys.exit(__doc__)
