# imap_util.py - IMAP helpers: error classes, response parsing and IDLE
import imaplib
import re
import socket
import ssl


class IMAPFailure(Exception):
    """A failed IMAP request, with an error class like SMTP failures have.

    rejected    the server answered NO, for example a failed LOGIN
    protocol    the server answered BAD or something unexpected
    timeout     the server didn't answer within LOAD_TEST_TIMEOUT
    connection  the connection was refused, reset or closed
    tls         the TLS handshake or certificate check failed
    """

    def __init__(self, error_class, detail):
        self.error_class = error_class
        super().__init__(f"{error_class}: {' '.join(str(detail).split())}")


def failure_from_exception(exc):
    if isinstance(exc, IMAPFailure):
        return exc
    if isinstance(exc, imaplib.IMAP4.abort):
        return IMAPFailure("connection", exc)
    if isinstance(exc, imaplib.IMAP4.error):
        # imaplib raises "<CMD> command error: BAD ..." for a BAD reply and
        # "command <CMD> illegal in state ..." for a client mistake. A refused
        # LOGIN (NO) is raised with only the server's text.
        arg = exc.args[0] if exc.args else ""
        text = arg.decode("utf-8", "replace") if isinstance(arg, bytes) else str(exc)
        if "command error" in text or "illegal in state" in text:
            return IMAPFailure("protocol", text)
        return IMAPFailure("rejected", f"LOGIN NO {text}")
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return IMAPFailure("timeout", str(exc) or "no reply in time")
    if isinstance(exc, ssl.SSLError):
        return IMAPFailure("tls", exc)
    if isinstance(exc, OSError):
        return IMAPFailure("connection", exc)
    return IMAPFailure("protocol", f"{type(exc).__name__}: {exc}")


def ok(response, command):
    """Raise IMAPFailure unless an imaplib (type, data) response is OK."""
    typ, data = response
    if typ != "OK":
        detail = b" ".join(d for d in data if isinstance(d, bytes)).decode("utf-8", "replace")
        raise IMAPFailure("rejected" if typ == "NO" else "protocol", f"{command} {typ} {detail}")
    return data


def quote(name):
    """A mailbox name as an IMAP quoted string."""
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


_LIST = re.compile(rb'^\((?P<flags>[^)]*)\) (?:"(?:[^"\\]|\\.)*"|NIL) (?P<name>.+)$')


def folder_names(list_data):
    """Selectable mailbox names from the data of a LIST response."""
    names = []
    for line in list_data:
        literal = None
        if isinstance(line, tuple):  # the name came as a literal: (b'(...) "/" {9}', b'My Folder')
            line, literal = line
        match = _LIST.match(line or b"")
        if not match or b"\\noselect" in match.group("flags").lower():
            continue
        if literal is not None:
            names.append(literal.decode("utf-8", "replace"))
            continue
        name = match.group("name").decode("utf-8", "replace")
        if name.startswith('"') and name.endswith('"'):
            name = name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        names.append(name)
    return names


_UID = re.compile(rb"\bUID (\d+)")


def fetched_uids(fetch_data):
    """The UIDs in the data of a UID FETCH response, in order, without repeats."""
    uids = []
    for item in fetch_data:
        head = item[0] if isinstance(item, tuple) else item
        match = _UID.search(head or b"")
        if match and match.group(1) not in uids:
            uids.append(match.group(1))
    return uids


def literal_bytes(fetch_data):
    """Bytes of message data in a FETCH response."""
    return sum(len(item[1]) for item in fetch_data if isinstance(item, tuple))


def idle_wait(mail, seconds, stop_on_new=False):
    """
    Send IDLE and wait up to seconds, as a mail app waits for new mail.

    Returns (tag, new, first_new_at): new counts the EXISTS updates that arrived,
    and first_new_at is the time.monotonic() when the first one did, or None.
    With stop_on_new it returns at the first one. idle_done() ends the IDLE.
    Python 3.12's imaplib has no IDLE, so this uses its internals; the wait uses
    gevent, which Locust runs on, because a socket timeout would break imaplib's
    reader.
    """
    import time

    import gevent  # only available under Locust

    tag = mail._new_tag()
    mail.send(tag + b" IDLE\r\n")
    line = mail.readline()
    if not line.startswith(b"+"):
        raise IMAPFailure("rejected" if b" NO " in line else "protocol", f"IDLE {line.decode('utf-8', 'replace')}")
    new, first_new_at = 0, None
    # The connection's socket timeout (LOAD_TEST_TIMEOUT) is for replies. A
    # quiet mailbox sends nothing during IDLE, so lift it while waiting and let
    # gevent's timer end the wait.
    sock = mail.sock
    reply_timeout = sock.gettimeout()
    sock.settimeout(None)
    try:
        with gevent.Timeout(seconds, False):  # leaves the block quietly when the time is up
            while True:
                line = mail.readline()
                if not line:
                    raise IMAPFailure("connection", "the server closed the connection during IDLE")
                if line.startswith(b"* BYE"):
                    raise IMAPFailure("connection", f"IDLE {line.decode('utf-8', 'replace')}")
                if line.rstrip().upper().endswith(b" EXISTS"):
                    new += 1
                    if first_new_at is None:
                        first_new_at = time.monotonic()
                    if stop_on_new:
                        break
    finally:
        sock.settimeout(reply_timeout)
    return tag, new, first_new_at


def idle_done(mail, tag):
    """End an IDLE started by idle_wait and check the server's reply."""
    mail.send(b"DONE\r\n")
    ok(mail._command_complete("IDLE", tag), "IDLE")
