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


# How much load each Locust user offers. Every one is a fixed schedule, so a
# slow server makes requests start late (and that lateness is logged) instead
# of quietly lowering the load.

def send_interval():
    """Seconds between messages from one SMTPSender."""
    return _positive_float("LOAD_TEST_SEND_INTERVAL", 60.0)


def think_time():
    """(min, max) seconds a mail app waits in IDLE between two actions."""
    low = _positive_float("LOAD_TEST_THINK_MIN", 30.0)
    high = _positive_float("LOAD_TEST_THINK_MAX", 90.0)
    if high < low:
        raise ConfigError(f"LOAD_TEST_THINK_MAX ({high}) must be at least LOAD_TEST_THINK_MIN ({low})")
    return low, high


def session_minutes():
    """Mean minutes a mail app stays signed in before it signs out and back in."""
    return _positive_float("LOAD_TEST_SESSION_MINUTES", 15.0)


def signin_interval():
    """Seconds between sign-ins from one IMAPSignIn."""
    return _positive_float("LOAD_TEST_SIGNIN_INTERVAL", 10.0)


def inbound_interval():
    """Seconds between messages from one InboundSender."""
    return _positive_float("LOAD_TEST_INBOUND_INTERVAL", 60.0)


def outbound_interval():
    """Seconds between messages from one OutboundSender."""
    return _positive_float("LOAD_TEST_OUTBOUND_INTERVAL", 60.0)


def sink_log():
    """The CSV file outbound_sink.py writes and OutboundSender reads."""
    return Path(os.environ.get("LOAD_TEST_SINK_LOG") or HERE / "results" / "sink" / "arrivals.csv")


def check_sink():
    """Raise ConfigError unless outbound_sink.py has started writing its log."""
    if not sink_log().is_file():
        raise ConfigError(f"{sink_log()} doesn't exist. Start outbound_sink.py on this machine "
                          "before a test with OutboundSender, with the same LOAD_TEST_SINK_LOG, "
                          "or leave OutboundSender out with --exclude-tags outbound.")


def loss_seconds():
    """Seconds after which an accepted message that hasn't arrived counts as lost."""
    return _positive_float("LOAD_TEST_LOSS_SECONDS", 60.0)


def user_counts():
    """
    {user class name: count} from LOAD_TEST_USER_COUNTS, such as
    "SMTPSender=18,DeliveryWatcher=50", or None when it isn't set. The campaign
    scripts use it to start an exact number of each user instead of sharing
    --users by weight.
    """
    raw = (os.environ.get("LOAD_TEST_USER_COUNTS") or "").strip()
    if not raw:
        return None
    counts = {}
    for item in raw.split(","):
        name, sep, value = item.strip().partition("=")
        if not sep or not name.strip() or not value.strip().isdigit():
            raise ConfigError(f"LOAD_TEST_USER_COUNTS must look like SMTPSender=10,IMAPReader=50, not {raw!r}")
        counts[name.strip()] = int(value)
    if not any(counts.values()):
        raise ConfigError("LOAD_TEST_USER_COUNTS starts no users.")
    return counts


RAW_DIR = Path(os.environ.get("LOAD_TEST_RAW_DIR") or HERE / "results" / "raw")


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
    send_interval()
    think_time()
    session_minutes()
    signin_interval()
    inbound_interval()
    outbound_interval()
    loss_seconds()
    user_counts()
    if CA_FILE is not None:
        if not os.path.isfile(CA_FILE):
            raise ConfigError(f"LOAD_TEST_CA_FILE {CA_FILE!r} doesn't exist.")
        try:
            tls_context()
        except (ssl.SSLError, OSError) as e:
            raise ConfigError(f"LOAD_TEST_CA_FILE {CA_FILE!r} isn't a usable PEM CA file: {e}") from None
