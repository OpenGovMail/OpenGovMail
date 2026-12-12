# smtp_replies.py - Turn every SMTP failure into one error class
"""
A load test that treats a refusal as success measures the wrong thing. Every
SMTP reply that isn't the expected one is a failure, and gets one of these
error classes, so the report can say why requests failed:

    rate_limited  4xx that says the client sent too much (Postfix anvil limits,
                  Rspamd ratelimit), for example 421 4.7.0 too many connections
    greylisted    4xx from greylisting, for example 451 4.7.1 Try again later
    temporary     any other 4xx (421, 450, 451, 452 and others)
    permanent     any 5xx
    timeout       the server didn't answer within LOAD_TEST_TIMEOUT
    connection    the connection was refused, reset or closed
    tls           the TLS handshake or certificate check failed
    protocol      a reply that isn't 4xx or 5xx but isn't the expected one either,
                  or the server lacks STARTTLS or AUTH
"""
import smtplib
import socket
import ssl

RATE_LIMITED = "rate_limited"
GREYLISTED = "greylisted"
TEMPORARY = "temporary"
PERMANENT = "permanent"
TIMEOUT = "timeout"
CONNECTION = "connection"
TLS = "tls"
PROTOCOL = "protocol"

ERROR_CLASSES = (RATE_LIMITED, GREYLISTED, TEMPORARY, PERMANENT, TIMEOUT, CONNECTION, TLS, PROTOCOL)

# Postfix: "too many connections", "too many recipients", "too much mail",
# "too many new TLS sessions". Rspamd: "Ratelimit exceeded", "rate limit exceeded".
_RATE_LIMIT_WORDS = ("too many", "too much mail", "ratelimit", "rate limit", "rate-limit")
# Rspamd and postgrey: "Try again later", "Greylisted", "greylisting in action".
_GREYLIST_WORDS = ("greylist", "graylist", "try again later")


class SMTPFailure(Exception):
    """A failed SMTP request, with its error class and the server's reply."""

    def __init__(self, error_class, code=None, reply=""):
        self.error_class = error_class
        self.code = code
        self.reply = reply
        detail = f"{code} {reply}".strip() if code is not None else reply
        super().__init__(f"{error_class}: {detail}" if detail else error_class)


def _text(reply):
    if isinstance(reply, bytes):
        return reply.decode("utf-8", "replace")
    return str(reply or "")


def classify_reply(code, reply=""):
    """The error class of an SMTP reply code that the client didn't expect."""
    text = _text(reply).lower()
    if 400 <= code < 500:
        if any(w in text for w in _RATE_LIMIT_WORDS):
            return RATE_LIMITED
        if any(w in text for w in _GREYLIST_WORDS):
            return GREYLISTED
        return TEMPORARY
    if 500 <= code < 600:
        return PERMANENT
    return PROTOCOL


def failure_from_reply(code, reply=""):
    return SMTPFailure(classify_reply(code, reply), code, " ".join(_text(reply).split()))


def expect(reply, expected):
    """Raise SMTPFailure unless (code, text) from smtplib has the expected code."""
    code, text = reply
    if code != expected:
        raise failure_from_reply(code, text)


def check_refused(refused):
    """send_message() returns the recipients it refused instead of raising when
    some were accepted. Any refused recipient is a failure."""
    if refused:
        code, text = next(iter(refused.values()))
        raise failure_from_reply(code, text)


def failure_from_exception(exc):
    """Map an exception raised during an SMTP session to an SMTPFailure."""
    if isinstance(exc, SMTPFailure):
        return exc
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        code, text = next(iter(exc.recipients.values()))
        return failure_from_reply(code, text)
    if isinstance(exc, smtplib.SMTPResponseException):
        # SMTPConnectError, SMTPHeloError, SMTPAuthenticationError,
        # SMTPSenderRefused and SMTPDataError all carry the reply.
        return failure_from_reply(exc.smtp_code, exc.smtp_error)
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return SMTPFailure(TIMEOUT, reply=str(exc) or "no reply in time")
    if isinstance(exc, ssl.SSLError):
        return SMTPFailure(TLS, reply=str(exc))
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return SMTPFailure(PROTOCOL, reply=str(exc))
    if isinstance(exc, (smtplib.SMTPServerDisconnected, ConnectionError, OSError)):
        return SMTPFailure(CONNECTION, reply=str(exc) or type(exc).__name__)
    return SMTPFailure(PROTOCOL, reply=f"{type(exc).__name__}: {exc}")
