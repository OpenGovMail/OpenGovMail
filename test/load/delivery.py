# delivery.py - Match inbound messages with their arrival, and find lost ones
import logging
import re
import time

logger = logging.getLogger(__name__)

TOKEN_HEADER = "X-Load-Test-Token"
LOST = "lost"
DUPLICATE = "duplicate"

_TOKEN = re.compile(rb"^X-Load-Test-Token:[ \t]*([0-9A-Za-z]+)", re.I | re.M)
_UID = re.compile(rb"\bUID (\d+)")


class DeliveryFailure(Exception):
    """
    A message that was lost or stored twice, with an error class like other failures.
    The text leaves out the token, so Locust counts each kind as one error; the
    token is in the raw log's detail column.
    """

    def __init__(self, error_class, detail):
        self.error_class = error_class
        super().__init__(f"{error_class}: {detail}")


def tokens_in_fetch(fetch_data, after_uid):
    """(uid, token) for each message above after_uid in a UID FETCH of the token header."""
    found = []
    for item in fetch_data:
        if not isinstance(item, tuple):
            continue
        uid = _UID.search(item[0] or b"")
        if not uid or int(uid.group(1)) <= after_uid:
            continue  # "n:*" returns the last message even when it's older than n
        token = _TOKEN.search(item[1] or b"")
        found.append((int(uid.group(1)), token.group(1).decode() if token else None))
    return found


class Tracker:
    """
    Matches each message accepted on port 25 with its arrival in the watched mailbox.

    report(name, started, seconds, failure=None, context=None) reports a delivery,
    and is given a DeliveryFailure for a lost or repeated message. Senders and
    watchers in the same process share one Tracker, so senders only send tracked
    mail to mailboxes watched in their own process.
    """

    def __init__(self, report, loss_seconds, clock=time.monotonic):
        self.report = report
        self.loss_seconds = loss_seconds
        self.clock = clock
        self.pending = {}     # token -> (started wall time, start on clock, recipient, late_ms)
        self.delivered = {}   # token -> UID it arrived as
        self.watched = {}     # address -> number of watchers on it

    def watch(self, address):
        self.watched[address] = self.watched.get(address, 0) + 1

    def unwatch(self, address):
        if self.watched.get(address, 0) <= 1:
            self.watched.pop(address, None)
        else:
            self.watched[address] -= 1

    def recipients(self):
        return list(self.watched)

    def accepted(self, token, recipient, started, start, late_ms):
        """The server answered 250 to the message, which a session started at start."""
        self.pending[token] = (started, start, recipient, late_ms)

    def arrived(self, token, uid, at):
        """
        A watcher saw the message carrying token, as uid, at time at on clock.

        Two watchers on one mailbox both see each message under the same UID; the
        same token under another UID means the server stored the message twice.
        """
        if token in self.pending:
            started, start, recipient, late_ms = self.pending.pop(token)
            self.delivered[token] = uid
            self.report("delivery", started, at - start,
                        context={"late_ms": late_ms, "detail": token})
        elif token in self.delivered and self.delivered[token] != uid:
            self.report("delivery", time.time(), 0.0,
                        failure=DeliveryFailure(DUPLICATE, "a message was stored twice"),
                        context={"detail": token})
        # Otherwise it's from another process or an earlier run: not ours to judge.

    def check(self):
        """Report every pending message older than loss_seconds as lost."""
        now = self.clock()
        for token, (started, start, recipient, late_ms) in list(self.pending.items()):
            if now - start > self.loss_seconds:
                del self.pending[token]
                logger.warning("Lost message %s to %s: accepted %.0f s ago and not in the inbox",
                               token, recipient, now - start)
                self.report("delivery", started, now - start,
                            failure=DeliveryFailure(
                                LOST, f"accepted but not in the inbox within {self.loss_seconds:g} s"),
                            context={"late_ms": late_ms, "detail": token})
