# config.py - Settings for the load test, read from the command line and environment variables
"""
The mail server comes from Locust's own --host option (or LOCUST_HOST).
Everything else comes from environment variables starting with LOAD_TEST_.
There is no .env file and there are no built-in users: check() stops the test
at start when a setting is missing or wrong.
"""
import os
import ssl
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent

SMTP_PORT = 587   # submission, upgraded with STARTTLS
IMAP_PORT = 993   # IMAP over TLS; plain or STARTTLS IMAP is never used

USERS_FILE = Path(os.environ.get("LOAD_TEST_USERS_FILE") or HERE / "test_data" / "users.csv")
CA_FILE = os.environ.get("LOAD_TEST_CA_FILE") or None
ATTACHMENTS_DIR = HERE / "test_data" / "attachments"

# Largest attachment the test sends. Base64 adds about a third, so 6 MB stays
# under a 10 MB message size limit.
MAX_ATTACHMENT_SIZE_BYTES = 6 * 1024 * 1024


class ConfigError(Exception):
    """A setting is missing or wrong, so the test can't start."""


def _positive_float(name, default):
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a number of seconds, not {raw!r}") from None
    if value <= 0:
        raise ConfigError(f"{name} must be greater than 0, not {raw!r}")
    return value


def timeout():
    """Seconds to wait for the server before a request counts as timed out."""
    return _positive_float("LOAD_TEST_TIMEOUT", 30.0)


def mail_host(host):
    """
    The mail server's hostname from Locust's --host.

    Accepts a bare hostname (mail.example.com) or a URL (https://mail.example.com),
    because the Locust web UI expects a URL. Ports and paths are ignored: the test
    always uses port 587 for SMTP and 993 for IMAP.
    """
    host = (host or "").strip()
    if not host:
        raise ConfigError("Set the mail server with --host <hostname> or LOCUST_HOST.")
    name = urlsplit(host if "://" in host else "//" + host).hostname
    if not name:
        raise ConfigError(f"--host {host!r} doesn't contain a hostname.")
    return name


def tls_context():
    """
    A TLS context that verifies the server's certificate and hostname.

    LOAD_TEST_CA_FILE names a PEM file with the CA that signed the server's
    certificate, for a server with a private or self-signed CA. Without it, the
    system's trusted CAs are used. Certificate checks are never turned off.
    """
    context = ssl.create_default_context(cafile=CA_FILE)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


def check():
    """Raise ConfigError if a setting that doesn't depend on --host is wrong."""
    timeout()
    if CA_FILE is not None:
        if not os.path.isfile(CA_FILE):
            raise ConfigError(f"LOAD_TEST_CA_FILE {CA_FILE!r} doesn't exist.")
        try:
            tls_context()
        except (ssl.SSLError, OSError) as e:
            raise ConfigError(f"LOAD_TEST_CA_FILE {CA_FILE!r} isn't a usable PEM CA file: {e}") from None
