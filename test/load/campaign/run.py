#!/usr/bin/env python3
# run.py - One load test run of the capacity campaign, from a reset server to its summary
"""
Runs on the load generator, from this folder, with the load test's virtual
environment. Each run:

1. resets the server to the snapshot and waits until it signs in and takes mail
2. measures the round trip and the clock offset between the machines
3. starts the samplers on the server and on this machine
4. runs Locust with the scenario's users for ramp-up, warm-up, the steady
   window and a drain, so late deliveries are still seen
5. fetches the samples, analyzes the window with analyze.py, checks the run's
   validity and the pass conditions the logs can't show, and writes run.json
   and metadata.json

  python3 run.py --server root@12.34.56.78 --scenario mail-flow --load 6000 --runs 5

A run whose run.json exists and is valid is reused, so a campaign that stopped
can start again where it was. An invalid run is kept as run-NN.invalid-K and
run again, up to 3 times. README.md describes the settings.
"""
import argparse
import csv
import imaplib
import json
import os
import platform
import resource
import shlex
import shutil
import smtplib
import socket
import ssl
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOAD = HERE.parent
sys.path.insert(0, str(LOAD))

import analyze  # noqa: E402
import checks  # noqa: E402
import scenarios  # noqa: E402
from server import hardware  # noqa: E402

# Seconds of each part of a run, by kind: Locust spawns the users over ramp,
# the window starts skip seconds after the start and lasts window seconds.
TIMINGS = {
    "step": {"ramp": 60, "skip": 120, "window": 300},
    "bisect": {"ramp": 60, "skip": 120, "window": 600},
    "confirm": {"ramp": 120, "skip": 300, "window": 900},
}
DRAIN = 90           # after the window: LOAD_TEST_LOSS_SECONDS (60) and a margin
READY_TIMEOUT = 600  # seconds to wait for the server after a reset
BOUNCE_MARGIN = 30   # seconds after the window in which a bounce can still be for a message sent in it
MAX_ATTEMPTS = 3     # invalid attempts at one run before the campaign stops
REMOTE_STATE = "/var/lib/opengovmail-loadtest"


class RunError(Exception):
    """The run couldn't produce a result; it counts as an invalid attempt."""


class CampaignError(Exception):
    """The campaign can't go on."""


def log(*args):
    print(time.strftime("%H:%M:%S"), *args, file=sys.stderr, flush=True)


def fmt_load(load):
    return f"{load:g}"


# ---------------------------------------------------------------- the server

class Server:
    """Runs server.py on the server, over SSH, or here with --server local."""

    def __init__(self, target, checkout, namespace):
        self.target = target
        self.checkout = checkout
        self.namespace = namespace

    def _argv(self, command):
        if self.target == "local":
            return ["sh", "-c", command]
        return ["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=30", self.target, command]

    def shell(self, command, timeout=120):
        p = subprocess.run(self._argv(command), capture_output=True, text=True, timeout=timeout)
        if p.returncode != 0:
            raise RunError(f"On the server, {command!r} failed: {p.stderr.strip() or p.stdout.strip()}")
        return p.stdout

    def server_py(self, args, timeout=120):
        folder = shlex.quote(f"{self.checkout}/test/load/campaign")
        cmd = (f'S=; [ "$(id -u)" -eq 0 ] || S="sudo -n"; cd {folder} && '
               f"$S python3 server.py -n {shlex.quote(self.namespace)} {args}")
        try:
            return json.loads(self.shell(cmd, timeout))
        except subprocess.TimeoutExpired:
            raise RunError(f"server.py {args} didn't finish in {timeout} s") from None
        except json.JSONDecodeError as e:
            raise RunError(f"server.py {args} printed something that isn't JSON: {e}") from None

    def fetch(self, remote_dir, local_dir):
        """Copy a folder from the server, then delete it there."""
        local_dir.mkdir(parents=True, exist_ok=True)
        if self.target == "local":
            shutil.copytree(remote_dir, local_dir, dirs_exist_ok=True)
        else:
            ssh = subprocess.Popen(self._argv(f"tar -C {shlex.quote(remote_dir)} -cf - ."), stdout=subprocess.PIPE)
            subprocess.run(["tar", "-C", str(local_dir), "-xf", "-"], stdin=ssh.stdout, check=True, timeout=600)
            if ssh.wait(timeout=60) != 0:
                raise RunError(f"Couldn't copy {remote_dir} from the server")
        self.shell(f"rm -rf -- {shlex.quote(remote_dir)}")

    def clock_offset_ms(self):
        try:
            return checks.chrony_offset_ms(self.shell("chronyc tracking", timeout=30))
        except (RunError, subprocess.TimeoutExpired):
            return None


# ---------------------------------------------------------------- measurements

def rtt_ms(host, port=993, samples=20):
    """The median time of a TCP handshake with the server: one round trip."""
    times = []
    for _ in range(samples):
        start = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=5):
                times.append((time.perf_counter() - start) * 1000)
        except OSError:
            pass
        time.sleep(0.05)
    return statistics.median(times) if times else None


def local_clock_offset_ms():
    try:
        out = subprocess.run(["chronyc", "tracking"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    return checks.chrony_offset_ms(out)


def first_user(users_file):
    with open(users_file, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            return row
    raise CampaignError(f"{users_file} has no users. Create them with provision_users.py first.")


def wait_ready(host, ca_file, users_file, timeout=READY_TIMEOUT):
    """Wait until a test user can sign in over IMAP and Postfix answers on port 25."""
    user = first_user(users_file)
    context = ssl.create_default_context(cafile=ca_file)
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            with imaplib.IMAP4_SSL(host, 993, ssl_context=context, timeout=15) as imap:
                imap.login(user["email"], user["password"])
                imap.logout()
            with smtplib.SMTP(host, 25, timeout=15) as smtp:
                smtp.ehlo("loadgen.test")
            return
        except (OSError, imaplib.IMAP4.error, smtplib.SMTPException) as e:
            last = e
            time.sleep(5)
    raise RunError(f"The server wasn't ready {timeout} s after the reset: {last}")


def raise_open_files(needed):
    """Each Locust user holds a socket or two, so raise the open-file limit as far as allowed."""
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    want = hard if hard != resource.RLIM_INFINITY else 1 << 20
    if soft < want:
        resource.setrlimit(resource.RLIMIT_NOFILE, (want, hard))
    if want < needed:
        log(f"Warning: {needed} open files may be needed, but the limit is {want}.")


def versions():
    out = {"python": platform.python_version()}
    try:
        out["locust"] = subprocess.run([sys.executable, "-m", "locust", "--version"], capture_output=True,
                                       text=True, timeout=60).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        out["locust"] = "unknown"
    try:
        out["checkout"] = subprocess.run(["git", "-C", str(HERE), "rev-parse", "HEAD"], capture_output=True,
                                         text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        out["checkout"] = "unknown"
    return out


# ---------------------------------------------------------------- one run

def locust_command(cfg, plan, timing, run_dir):
    seconds = timing["skip"] + timing["window"] + DRAIN
    return [
        sys.executable, "-m", "locust", "-f", str(LOAD / "locustfile.py"), "--headless",
        "--host", cfg.host, "--users", str(plan.total_users),
        "--spawn-rate", f"{max(plan.total_users / timing['ramp'], 0.1):.3f}",
        "--run-time", f"{seconds}s", "--stop-timeout", "30", "--only-summary",
        "--csv", str(run_dir / "locust"),
    ]


def locust_env(cfg, plan, run_dir):
    env = dict(os.environ)
    env.update(plan.locust_env())
    env.update({
        "LOAD_TEST_RAW_DIR": str(run_dir / "raw"),
        "LOAD_TEST_CA_FILE": str(cfg.ca_file),
        "LOAD_TEST_USERS_FILE": str(cfg.users_file),
        "LOAD_TEST_SINK_LOG": str(cfg.sink_log),
    })
    return env


def execute(cfg, scenario, kind, load, run_dir):
    """Run once and return its summary: analyze.py's run summary with checks, validity and the plan."""
    plan = scenarios.plan(scenario, load)
    timing = TIMINGS[kind]
    server = Server(cfg.server, cfg.checkout, cfg.namespace)
    if plan.needs_sink and not Path(cfg.sink_log).is_file():
        raise CampaignError(f"{cfg.sink_log} doesn't exist. Is the outbound sink running? setup_loadgen.sh starts it.")
    run_dir.mkdir(parents=True)
    remote_dir = f"{REMOTE_STATE}/runs/{scenario}-{kind}-{fmt_load(load)}-{run_dir.name}-{int(time.time())}"
    meta = {"scenario": scenario, "kind": kind, "load": load, "unit": analyze.SCENARIOS[scenario]["unit"],
            "timing": dict(timing, drain=DRAIN), "plan": plan.as_dict(), "loadgen": {"hardware": hardware(),
            "versions": versions()}}

    if not cfg.no_reset:
        log(f"Resetting the server for {run_dir}")
        meta["reset"] = server.server_py("reset", timeout=3600)
    wait_ready(cfg.host, cfg.ca_file, cfg.users_file)
    meta["server"] = server.server_py("info")
    rtt = rtt_ms(cfg.host)
    remote_offset, local_offset = server.clock_offset_ms(), local_clock_offset_ms()
    # Each is an offset from NTP, so they can be at most their sum apart.
    clock = remote_offset + local_offset if remote_offset is not None and local_offset is not None else None
    meta["network"] = {"rtt_ms": rtt, "clock_offset_ms": clock}

    server.server_py(f"samplers start {shlex.quote(remote_dir)}")
    local = subprocess.Popen([sys.executable, str(HERE / "samplers.py"), "node", "--out", str(run_dir / "loadgen-node.csv")],
                             stderr=open(run_dir / "loadgen-node.err", "w", encoding="utf-8"))  # noqa: SIM115
    raise_open_files(plan.total_users * 3 + 1024)
    cmd = locust_command(cfg, plan, timing, run_dir)
    meta["locust_command"] = cmd[1:]
    log(f"Running {scenario} at {fmt_load(load)} {meta['unit']}: {plan.total_users} users, "
        f"{timing['skip'] + timing['window'] + DRAIN} s")
    t0 = time.time()
    try:
        with open(run_dir / "locust.log", "w", encoding="utf-8") as out:
            code = subprocess.run(cmd, cwd=LOAD, env=locust_env(cfg, plan, run_dir), stdout=out,
                                  stderr=subprocess.STDOUT).returncode
    finally:
        local.terminate()
        local.wait(timeout=30)
        server.server_py(f"samplers stop {shlex.quote(remote_dir)}")
    meta["started"], meta["ended"], meta["locust_exit"] = t0, time.time(), code
    server.fetch(remote_dir, run_dir / "server")
    pulls = server.server_py(f"events {t0:.0f}")
    bounces = server.server_py(f"bounces {t0:.0f}", timeout=300)
    (run_dir / "server" / "raven-bounces.json").write_text(json.dumps(bounces, indent=2) + "\n")

    raw = sorted((run_dir / "raw").glob("*.csv"))
    if code not in (0, 1) or not raw:
        raise RunError(f"Locust exited with {code} and wrote {len(raw)} raw logs. See {run_dir / 'locust.log'}.")
    start, end = t0 + timing["skip"], t0 + timing["skip"] + timing["window"]
    try:
        summary = analyze.analyze_run(analyze.read_raw([str(p) for p in raw]), start=start, duration=timing["window"])
    except analyze.AnalysisError as e:
        raise RunError(str(e)) from None

    loadgen = checks.node_summary(checks.read_csv(run_dir / "loadgen-node.csv"), start, end)
    node = checks.node_summary(checks.read_csv(run_dir / "server" / "node.csv"), start, end)
    queue = checks.queue_check(checks.read_csv(run_dir / "server" / "postfix-queue.csv"), start, end)
    restarts = checks.restarts_check(checks.read_csv(run_dir / "server" / "restarts.csv"))
    valid, reasons = checks.validity(loadgen, node, pulls, rtt, clock)
    for name, result in (("Postfix queue", queue), ("pod restarts", restarts)):
        if result is None:
            valid = False
            reasons.append(f"the {name} wasn't sampled")
    summary["checks"] = {"offered load delivered": scenarios.offered_check(plan.as_dict(), summary)}
    if queue is not None:
        summary["checks"]["Postfix queue growth"] = {"ok": queue["ok"], "detail": queue["detail"]}
    if restarts is not None:
        summary["checks"]["pod restarts"] = restarts
    summary["validity"] = {"valid": valid, "reasons": reasons, "notes": checks.steal_notes(node)}
    # A message Raven refused for good through one of its known defects is lost
    # to Raven, not to load. It's reported, but doesn't fail the level.
    refused = [b for b in bounces if start <= b["time"] <= end + BOUNCE_MARGIN]
    summary["raven_bounces"] = refused
    summary["lost_explained"] = min(summary["lost"], sum(1 for b in refused if b["defect"]))
    summary["resources"] = {"loadgen": loadgen, "server": node,
                            "pods": checks.pod_summary(checks.read_csv(run_dir / "server" / "pods.csv"), start, end),
                            "postfix_queue": queue, "image_pulls": pulls}
    summary["meta"] = {k: meta[k] for k in ("scenario", "kind", "load", "unit")}
    (run_dir / "metadata.json").write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")
    (run_dir / "run.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return summary


# ---------------------------------------------------------------- runs and levels

def decisive(level):
    """Reasons more runs can't remove: everything but an interval that's still too wide."""
    return [r for r in level["reasons"] if "95% interval" not in r]


class Runner:
    """Runs and levels for one campaign, reusing what's already on disk."""

    def __init__(self, cfg, execute=execute):
        self.cfg = cfg
        self.execute = execute

    def level_dir(self, scenario, kind, load):
        return Path(self.cfg.out) / scenario / f"{kind}-{fmt_load(load)}"

    def get(self, scenario, kind, load, index):
        run_dir = self.level_dir(scenario, kind, load) / f"run-{index:02d}"
        summary_file = run_dir / "run.json"
        if summary_file.exists():
            summary = json.loads(summary_file.read_text())
            if summary["validity"]["valid"]:
                return summary
        reasons = []
        for _attempt in range(MAX_ATTEMPTS):
            if run_dir.exists():
                k = 1
                while run_dir.with_name(f"{run_dir.name}.invalid-{k}").exists():
                    k += 1
                run_dir.rename(run_dir.with_name(f"{run_dir.name}.invalid-{k}"))
            try:
                summary = self.execute(self.cfg, scenario, kind, load, run_dir)
            except RunError as e:
                reasons = [str(e)]
                log(f"Run {run_dir} failed: {e}")
                continue
            if summary["validity"]["valid"]:
                return summary
            reasons = summary["validity"]["reasons"]
            log(f"Run {run_dir} is invalid and will run again: {'; '.join(reasons)}")
        raise CampaignError(f"{MAX_ATTEMPTS} attempts at {run_dir} were invalid. The last: {'; '.join(reasons)}")

    def _level(self, scenario, kind, load, summaries):
        lv = analyze.analyze_level(summaries, scenario, load, analyze.SCENARIOS[scenario]["unit"])
        lv["kind"] = kind
        lv["server_steal"] = [((s.get("resources") or {}).get("server") or {}).get("cpu_steal") for s in summaries]
        path = self.level_dir(scenario, kind, load) / "level.json"
        path.write_text(json.dumps(lv, indent=2, sort_keys=True) + "\n")
        log(f"{scenario} {kind} at {fmt_load(load)}: {lv['verdict']} after {lv['runs']} runs"
            + (f" ({'; '.join(lv['reasons'])})" if lv["reasons"] else ""))
        return lv

    def level(self, scenario, kind, load, runs):
        """A fixed number of runs at one load."""
        return self._level(scenario, kind, load, [self.get(scenario, kind, load, i) for i in range(1, runs + 1)])

    def confirm(self, scenario, load):
        """
        Runs at one load until the stopping rule says enough: at least 5, and up
        to 10 while an interval is wider than 10% of its mean. Stops early when
        a run already fails the load in a way more runs can't change.
        """
        summaries = []
        while True:
            summaries.append(self.get(scenario, "confirm", load, len(summaries) + 1))
            lv = analyze.analyze_level(summaries, scenario, load)
            if decisive(lv) or (len(summaries) >= analyze.MIN_RUNS and lv["stopping"] != "add a run"):
                return self._level(scenario, "confirm", load, summaries)


# ---------------------------------------------------------------- command line

def add_common(parser):
    g = parser.add_argument_group("where and how to run")
    g.add_argument("--server", help="SSH target of the server, such as root@12.34.56.78, or 'local'")
    g.add_argument("--checkout", default="OpenGovMail",
                   help="the repository's folder on the server, from the SSH user's home (default OpenGovMail)")
    g.add_argument("--namespace", default="opengovmail", help="the chart's namespace (default opengovmail)")
    g.add_argument("--host", default=os.environ.get("LOCUST_HOST") or "mail.example.com",
                   help="the mail server's hostname, as on its certificate (default mail.example.com)")
    g.add_argument("--ca-file", type=Path, default=LOAD / "test_data" / "ca.pem")
    g.add_argument("--users-file", type=Path, default=LOAD / "test_data" / "users.csv")
    g.add_argument("--sink-log", type=Path, default=Path(REMOTE_STATE) / "sink" / "arrivals.csv")
    g.add_argument("--out", type=lambda p: Path(p).resolve(), default=LOAD / "results" / "campaign", help="where results go")
    g.add_argument("--no-reset", action="store_true", help="don't reset the server before each run")
    g.add_argument("--dry-run", action="store_true", help="print what would run, and run nothing")


def check_common(parser, cfg):
    if cfg.dry_run:
        return
    if not cfg.server:
        parser.error("--server is required")
    for name in ("ca_file", "users_file"):
        if not getattr(cfg, name).is_file():
            parser.error(f"{getattr(cfg, name)} doesn't exist")


def dry_run_execute(cfg, scenario, kind, load, run_dir):
    plan = scenarios.plan(scenario, load)
    timing = TIMINGS[kind]
    env = " ".join(f"{k}={v}" for k, v in sorted(plan.locust_env().items()))
    print(f"{run_dir}: {env} {shlex.join(locust_command(cfg, plan, timing, run_dir)[1:])}")
    raise CampaignError("dry run")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--scenario", required=True, choices=scenarios.SCENARIOS)
    parser.add_argument("--load", type=float, required=True, help="the load, in the scenario's unit")
    parser.add_argument("--kind", choices=sorted(TIMINGS), default="confirm",
                        help="the run's length: step 5 min, bisect 10 min or confirm 15 min windows")
    parser.add_argument("--runs", type=int, default=1, help="how many runs at this load (default 1)")
    add_common(parser)
    cfg = parser.parse_args(argv)
    check_common(parser, cfg)
    runner = Runner(cfg, dry_run_execute if cfg.dry_run else execute)
    try:
        lv = runner.level(cfg.scenario, cfg.kind, cfg.load, cfg.runs)
    except CampaignError as e:
        if cfg.dry_run:
            return 0
        print(f"run.py: {e}", file=sys.stderr)
        return 1
    print(json.dumps({k: lv[k] for k in ("scenario", "load", "runs", "verdict", "reasons", "stopping")}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
