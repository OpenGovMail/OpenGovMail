# outbound.py - Mail to another domain, through the Postfix queue and OpenDKIM, to the sink
import csv
import time
import uuid

import gevent
from locust import tag, task

import config
import trackers
from delivery import TOKEN_HEADER, sink_arrival
from reporting import Schedule
from smtp_tester import _Submitter

DOMAIN = "remote.test"  # outbound_sink.py takes all of it; .test is reserved and never on the internet
_followers = set()


def get_tracker(environment):
    """The process's outbound Tracker, reading the sink's log. Arrivals are on the wall clock."""
    tracker = trackers.get_tracker(environment, "OUTBOUND", "OutboundSender", clock=time.time)
    if not _followers:
        _followers.add(gevent.spawn(follow, config.sink_log(), tracker))
    return tracker


class OutboundSender(_Submitter):
    """
    Sends one message every LOAD_TEST_OUTBOUND_INTERVAL seconds to a remote.test
    address, signed in on port 587 as a test user, as a mail app sends mail to
    another domain.

    Postfix queues it, OpenDKIM signs it, and Postfix delivers it to the MX of
    remote.test: outbound_sink.py on the load generator. delivery is the time
    from the start of the send session until the sink has the whole message.
    """

    weight = 1
    request_type = "OUTBOUND"

    def on_start(self):
        super().on_start()
        self.interval = config.outbound_interval()
        self.tracker = get_tracker(self.environment)

    @tag("outbound")
    @task
    def send_outbound(self):
        schedule = Schedule(self.rng.uniform(0, self.interval))
        while True:
            recipient = f"user{self.rng.randrange(1000):03d}@{DOMAIN}"
            token = uuid.uuid4().hex
            data = self._message(recipient, headers={TOKEN_HEADER: token})  # built before the clock starts
            late = schedule.wait()
            schedule.advance(self.interval)
            self.send_one(data, recipient, late, ctx={"detail": token},
                          on_accepted=lambda started, token=token, recipient=recipient, late=late:
                          self.tracker.accepted(token, recipient, started, started, late * 1000))


def follow(path, tracker, poll=0.2):
    """
    Read the rows outbound_sink.py appends to path, as they're written. Starts at
    the end, so arrivals from earlier runs are skipped. Each row gets a number,
    so the same token arriving twice is a duplicate.
    """
    number = 0
    with open(path, newline="", encoding="utf-8") as f:
        f.seek(0, 2)
        partial = ""
        while True:
            line = f.readline()
            if not line.endswith("\n"):
                partial += line  # the sink is still writing it, or there's nothing new
                gevent.sleep(poll)
                continue
            line, partial = partial + line, ""
            number += 1
            for row in csv.reader([line]):
                sink_arrival(row, number, tracker)
