# trackers.py - One delivery Tracker per process for each kind of mail, with its loss check
import logging
import time

import gevent

import config
from delivery import Tracker
from reporting import report

logger = logging.getLogger(__name__)

_trackers = {}


def get_tracker(environment, request_type, user, clock=time.monotonic):
    """
    The process's Tracker for request_type, such as INBOUND, started on first use.

    Deliveries are reported with that type and user. clock must be the one the
    arrival times are on: time.monotonic within this process, or time.time for
    arrivals another process records.
    """
    if request_type not in _trackers:
        def report_delivery(name, started, seconds, failure=None, context=None):
            report(environment, request_type, name, started, seconds, failure=failure,
                   context={"user": user, **(context or {})})

        tracker = Tracker(report_delivery, config.loss_seconds(), clock=clock)
        _trackers[request_type] = tracker
        gevent.spawn(_check_lost, tracker)

        def log_unresolved(**_):
            if tracker.pending:
                logger.info("%d %s messages were still on their way when the test stopped; "
                            "they count neither as delivered nor as lost",
                            len(tracker.pending), request_type.lower())

        environment.events.test_stop.add_listener(log_unresolved)
    return _trackers[request_type]


def _check_lost(tracker):
    while True:
        gevent.sleep(1)
        tracker.check()
