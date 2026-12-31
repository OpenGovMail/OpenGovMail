# reporting.py - Report timed requests to Locust, keep to a fixed schedule, and log every request raw
import csv
import os
import socket
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone


def report(environment, request_type, name, started, seconds, length=0, failure=None, context=None):
    """Fire one Locust request event. started is the wall-clock start (time.time())."""
    ctx = dict(context or {})
    ctx["started"] = started
    if failure is not None:
        ctx["error_class"] = failure.error_class
    environment.events.request.fire(
        request_type=request_type,
        name=name,
        response_time=seconds * 1000,
        response_length=length if failure is None else 0,
        exception=failure,
        context=ctx,
    )


@contextmanager
def timed(environment, request_type, name, classify, context=None):
    """
    Time the block and report it as one request.

    The block can set result["length"]. Any exception in the block is reported as
    a failure, after classify() maps it to an exception with an error_class, and is
    then raised again so the caller stops what it was doing.
    """
    result = {"length": 0}
    started, start = time.time(), time.perf_counter()
    try:
        yield result
    except Exception as exc:
        failure = classify(exc)
        report(environment, request_type, name, started, time.perf_counter() - start,
               failure=failure, context=context)
        if failure is exc:
            raise
        raise failure from exc
    report(environment, request_type, name, started, time.perf_counter() - start,
           length=result["length"], context=context)


class Schedule:
    """
    Intended start times that don't depend on how fast the server answers.

    A load test that waits for each reply before it sends the next request lowers
    its load when the server slows down, and never sees the requests it didn't
    send (coordinated omission). Here each request has an intended start time.
    If the previous one ran long, the next starts late, and the lateness is logged
    with it, so the analysis can add it to the response time.
    """

    def __init__(self, first_delay=0.0):
        self.next = time.monotonic() + first_delay

    def advance(self, seconds):
        self.next += seconds

    def remaining(self):
        return self.next - time.monotonic()

    def wait(self):
        """Sleep until the intended start. Returns how late it is, in seconds."""
        delay = self.remaining()
        if delay > 0:
            time.sleep(delay)  # gevent's cooperative sleep under Locust
        return max(0.0, -self.remaining())


RAW_COLUMNS = ("started", "user", "type", "name", "response_ms", "late_ms",
               "bytes", "ok", "error_class", "error", "detail")


class RawLog:
    """
    Every request, one CSV row each, in one file per process.

    Locust's own CSV includes the warm-up and rounds the times. This file keeps
    the wall-clock start (Unix seconds), the exact response time in ms, how late
    the request started against its schedule, the error class of a failure, and
    a detail such as an inbound message's token, for the analysis script to use.
    """

    def __init__(self, directory):
        os.makedirs(directory, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.path = os.path.join(directory, f"requests-{stamp}-{socket.gethostname()}-{os.getpid()}.csv")
        self.lock = threading.Lock()
        self.file = open(self.path, "w", newline="", encoding="utf-8")
        self.writer = csv.writer(self.file)
        self.writer.writerow(RAW_COLUMNS)

    def on_request(self, request_type, name, response_time, response_length, exception=None, context=None, **_):
        ctx = context or {}
        row = (
            f"{ctx.get('started', time.time() - response_time / 1000):.6f}",
            ctx.get("user", ""),
            request_type,
            name,
            f"{response_time:.3f}",
            f"{ctx.get('late_ms', 0.0):.3f}",
            response_length,
            0 if exception else 1,
            ctx.get("error_class", "") if exception else "",
            str(exception) if exception else "",
            ctx.get("detail", ""),
        )
        with self.lock:
            self.writer.writerow(row)

    def flush(self, **_):
        with self.lock:
            self.file.flush()

    def close(self, **_):
        with self.lock:
            if not self.file.closed:
                self.file.close()
