# scenarios.py - What each campaign scenario runs at a given load
"""
Turns a scenario and a load into Locust settings: how many of each user class
to start, the interval of each, and the throughput the run should reach.

  mail-flow      messages per hour: 50% inbound on port 25, 35% submitted to
                 test users, 15% submitted to remote.test, with 50 delivery
                 watchers, which are IMAP sessions
  imap-sessions  concurrent mail apps, with 600 submitted messages per hour
  outbound       messages per hour to remote.test, with 50 mail apps
  signin         IMAP sign-ins per minute, nothing else
"""
import math

# Seconds between two operations of one Locust user, roughly. More users at a
# longer interval keep sessions from overlapping within a user, so lateness
# comes from the server and not from the schedule.
TARGET_INTERVAL = 30.0

MAIL_FLOW_MIX = {"InboundSender": 0.50, "SMTPSender": 0.35, "OutboundSender": 0.15}
WATCHERS = 50
BACKGROUND_APPS = 50
BACKGROUND_MESSAGES = 600

# The setting that sets each sender's interval, and the request that counts
# one operation of it.
INTERVAL_ENV = {
    "SMTPSender": "LOAD_TEST_SEND_INTERVAL",
    "InboundSender": "LOAD_TEST_INBOUND_INTERVAL",
    "OutboundSender": "LOAD_TEST_OUTBOUND_INTERVAL",
    "IMAPSignIn": "LOAD_TEST_SIGNIN_INTERVAL",
}
OPERATION = {
    "SMTPSender": "SMTP send",
    "InboundSender": "INBOUND session",
    "OutboundSender": "OUTBOUND send",
    "IMAPSignIn": "IMAP login",
}

# IMAPReader's mean think time, which the campaign leaves at its default, and
# the shares of its actions that are FETCH of headers or of a body, as in
# READ_ACTIONS in imap_tester.py.
THINK_MEAN = 60.0
FETCH_SHARES = {"IMAP fetch_headers": 0.40, "IMAP fetch_body": 0.20}
# IMAPReader's mean session, LOAD_TEST_SESSION_MINUTES's default. A session of
# exponential length E takes ceil(E / think) actions, 1 / (1 - e^(-think/session))
# on average, and after it the reader waits one think time with no action before
# it signs in again. So it makes 1 / (2 - e^(-think/session)) of an action per
# think time: 93.9% at the defaults.
SESSION_MEAN = 900.0
ACTIONS_PER_THINK = 1 / (2 - math.exp(-THINK_MEAN / SESSION_MEAN))

SCENARIOS = ("mail-flow", "imap-sessions", "outbound", "signin")


class ScenarioError(ValueError):
    pass


class Plan:
    """The Locust settings for one scenario at one load."""

    def __init__(self, scenario, load):
        self.scenario = scenario
        self.load = load
        self.users = {}      # user class: count
        self.env = {}        # environment variables for Locust
        self.offered = {}    # "TYPE name": operations per hour the run should reach
        self.senders = {}    # "TYPE name": users that send it on a fixed schedule
        self.tags = None     # --tags, or None for every user class in self.users

    def add_sender(self, cls, per_hour):
        """Start enough cls users to send per_hour, each about TARGET_INTERVAL apart."""
        if per_hour <= 0:
            return
        count = max(1, round(per_hour * TARGET_INTERVAL / 3600))
        self.users[cls] = count
        self.env[INTERVAL_ENV[cls]] = f"{count * 3600 / per_hour:.6g}"
        self.offered[OPERATION[cls]] = self.offered.get(OPERATION[cls], 0) + per_hour
        self.senders[OPERATION[cls]] = self.senders.get(OPERATION[cls], 0) + count

    def add_readers(self, count):
        self.users["IMAPReader"] = count
        # Only FETCH is counted: LIST also runs at each sign-in, so its rows
        # aren't one action each.
        for name, share in FETCH_SHARES.items():
            self.offered[name] = count * 3600 / THINK_MEAN * ACTIONS_PER_THINK * share

    @property
    def total_users(self):
        return sum(self.users.values())

    @property
    def needs_sink(self):
        return "OutboundSender" in self.users

    def locust_env(self):
        env = dict(self.env)
        env["LOAD_TEST_USER_COUNTS"] = ",".join(f"{k}={v}" for k, v in sorted(self.users.items()))
        return env

    def as_dict(self):
        return {"scenario": self.scenario, "load": self.load, "users": dict(self.users),
                "env": self.locust_env(), "offered_per_hour": dict(self.offered),
                "senders": dict(self.senders)}


def plan(scenario, load):
    """The Plan for scenario at load, in the scenario's unit."""
    if load <= 0 or not math.isfinite(load):
        raise ScenarioError(f"The load must be a positive number, not {load!r}")
    p = Plan(scenario, load)
    if scenario == "mail-flow":
        for cls, share in MAIL_FLOW_MIX.items():
            p.add_sender(cls, load * share)
        p.users["DeliveryWatcher"] = WATCHERS
    elif scenario == "imap-sessions":
        p.add_readers(int(round(load)))
        p.add_sender("SMTPSender", BACKGROUND_MESSAGES)
    elif scenario == "outbound":
        p.add_sender("OutboundSender", load)
        p.add_readers(BACKGROUND_APPS)
    elif scenario == "signin":
        p.add_sender("IMAPSignIn", load * 60)
    else:
        raise ScenarioError(f"Unknown scenario {scenario!r}. The scenarios are {', '.join(SCENARIOS)}.")
    return p


def offered_check(plan_dict, run_summary, minimum=0.98):
    """
    Whether the run delivered the offered load, for each counted operation:
    successful operations in the window against the plan. An operation may fall
    short by 1 - minimum of the plan, or by three standard deviations of the
    count's chance variation if that is more. A user on a fixed schedule sends
    the rounded-down or rounded-up number of times in a window, a variance of
    at most 1/4 each; a reader's think time is exponential, so its count varies
    as a Poisson count does. Returns {"ok": bool, "detail": str}.
    """
    short = []
    operations = run_summary["operations"]
    seconds = run_summary["window"]["seconds"]
    senders = plan_dict.get("senders", {})
    for name, per_hour in sorted(plan_dict["offered_per_hour"].items()):
        op = operations.get(name, {"count": 0, "failures": 0})
        done = op["count"] - op["failures"]
        expected = per_hour * seconds / 3600
        variance = senders[name] / 4 if name in senders else expected
        slack = max((1 - minimum) * expected, 3 * math.sqrt(variance))
        if done < expected - slack:
            share = done / expected if expected else 1.0
            short.append(f"{name} reached {share:.1%} of {per_hour:,.0f} per hour, "
                         f"{done:.0f} of {expected:.0f} in the window")
    if short:
        return {"ok": False, "detail": "the offered load wasn't delivered: " + "; ".join(short)}
    return {"ok": True, "detail": "every operation reached the offered load, within its chance variation"}
