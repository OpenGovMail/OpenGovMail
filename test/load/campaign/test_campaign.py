# test_campaign.py - Unit tests for the campaign scripts. Run from test/load: python3 -m unittest -v
import importlib
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent))

import analyze  # noqa: E402
import checks  # noqa: E402
import config  # noqa: E402
import run  # noqa: E402
import samplers  # noqa: E402
import scenarios  # noqa: E402
import search  # noqa: E402
import server  # noqa: E402

# "campaign" is this folder, as a package, so campaign.py is campaign.campaign.
campaign = importlib.import_module("campaign.campaign")

STAT = "cpu  100 0 50 800 20 0 0 30 0 0\ncpu0 100 0 50 800 20 0 0 30 0 0\n"
STAT_LATER = "cpu  500 0 100 1300 20 0 0 80 0 0\n"
MEMINFO = "MemTotal:       16384000 kB\nMemFree:         1000000 kB\nMemAvailable:   12288000 kB\n"
DISKSTATS = """\
   8       0 sda 100 0 2000 0 50 0 4000 0 0 0 0
   8       1 sda1 90 0 1800 0 40 0 3000 0 0 0 0
 259       0 nvme0n1 10 0 100 0 5 0 300 0 0 0 0
 259       1 nvme0n1p1 9 0 90 0 4 0 200 0 0 0 0
   7       0 loop0 5 0 40 0 0 0 0 0 0 0 0
"""
NET_DEV = """\
Inter-|   Receive                                                |  Transmit
 face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed
    lo: 9999 10 0 0 0 0 0 0 9999 10 0 0 0 0 0 0
  eth0: 1000 10 0 0 0 0 0 0 2000 20 0 0 0 0 0 0
  eth1: 500 5 0 0 0 0 0 0 100 1 0 0 0 0 0 0
cni0: 7777 7 0 0 0 0 0 0 7777 7 0 0 0 0 0 0
vethabc123: 8888 8 0 0 0 0 0 0 8888 8 0 0 0 0 0 0
"""
CPU_STAT = "usage_usec 5000000\nuser_usec 3000000\nsystem_usec 2000000\nnr_periods 100\nnr_throttled 25\nthrottled_usec 400000\n"
UID = "0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0"
CID = "a" * 64


class ScenarioTest(unittest.TestCase):
    def test_mail_flow(self):
        p = scenarios.plan("mail-flow", 6000)
        # 3000 inbound an hour at about 30 s each: 25 senders, every 30 s.
        self.assertEqual(p.users, {"InboundSender": 25, "SMTPSender": 18, "OutboundSender": 8, "DeliveryWatcher": 50})
        self.assertEqual(p.env["LOAD_TEST_INBOUND_INTERVAL"], "30")
        self.assertEqual(p.env["LOAD_TEST_SEND_INTERVAL"], "30.8571")     # 18 * 3600 / 2100
        self.assertEqual(p.env["LOAD_TEST_OUTBOUND_INTERVAL"], "32")      # 8 * 3600 / 900
        self.assertEqual(p.offered, {"INBOUND session": 3000, "SMTP send": 2100, "OUTBOUND send": 900})
        self.assertEqual(p.total_users, 101)
        self.assertTrue(p.needs_sink)
        self.assertEqual(p.locust_env()["LOAD_TEST_USER_COUNTS"],
                         "DeliveryWatcher=50,InboundSender=25,OutboundSender=8,SMTPSender=18")

    def test_others(self):
        p = scenarios.plan("imap-sessions", 400)
        self.assertEqual(p.users, {"IMAPReader": 400, "SMTPSender": 5})
        # 400 apps, an action a minute less the slot after each session, 40% of them header fetches.
        self.assertAlmostEqual(scenarios.ACTIONS_PER_THINK, 0.9394, places=4)
        self.assertAlmostEqual(p.offered["IMAP fetch_headers"], 9600 * scenarios.ACTIONS_PER_THINK)
        self.assertAlmostEqual(p.offered["IMAP fetch_body"], 4800 * scenarios.ACTIONS_PER_THINK)
        self.assertFalse(p.needs_sink)
        p = scenarios.plan("signin", 120)   # 7200 an hour: 60 users, every 30 s
        self.assertEqual((p.users, p.env), ({"IMAPSignIn": 60}, {"LOAD_TEST_SIGNIN_INTERVAL": "30"}))
        p = scenarios.plan("signin", 1)     # one user, once a minute
        self.assertEqual((p.users, p.env), ({"IMAPSignIn": 1}, {"LOAD_TEST_SIGNIN_INTERVAL": "60"}))
        with self.assertRaises(scenarios.ScenarioError):
            scenarios.plan("burst", 1)
        with self.assertRaises(scenarios.ScenarioError):
            scenarios.plan("signin", 0)

    def test_fetch_shares_match_the_reader(self):
        try:
            import imap_tester
        except ImportError:
            self.skipTest("Locust isn't installed")
        total = sum(imap_tester.READ_ACTIONS.values())
        for name, share in scenarios.FETCH_SHARES.items():
            self.assertAlmostEqual(imap_tester.READ_ACTIONS[name.split()[1]] / total, share)
        import config
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(config.session_minutes() * 60, scenarios.SESSION_MEAN)
            self.assertEqual(sum(config.think_time()) / 2, scenarios.THINK_MEAN)

    def test_offered_check(self):
        p = scenarios.plan("outbound", 3600).as_dict()   # 3600 an hour: 3600 in an hour's window
        summary = {"window": {"seconds": 3600}, "operations": {
            "OUTBOUND send": {"count": 3550, "failures": 0},
            "IMAP fetch_headers": {"count": 1200, "failures": 0}, "IMAP fetch_body": {"count": 600, "failures": 0}}}
        self.assertTrue(scenarios.offered_check(p, summary)["ok"])
        summary["operations"]["OUTBOUND send"]["failures"] = 100   # 3450 of 3600 is 95.8%
        result = scenarios.offered_check(p, summary)
        self.assertFalse(result["ok"])
        self.assertIn("OUTBOUND send reached 95.8%", result["detail"])

    def test_offered_check_chance_variation(self):
        # The trial at 3000 messages an hour: 12 inbound senders offer 125 in
        # 300 s, and 121 is 1.6 standard deviations of chance short.
        p = scenarios.plan("mail-flow", 3000).as_dict()
        self.assertEqual(p["senders"]["INBOUND session"], 12)
        ops = {name: {"count": round(per_hour / 12), "failures": 0} for name, per_hour in p["offered_per_hour"].items()}
        ops["INBOUND session"]["count"] = 121
        summary = {"window": {"seconds": 300}, "operations": ops}
        self.assertTrue(scenarios.offered_check(p, summary)["ok"])
        ops["INBOUND session"]["count"] = 119   # more than 3 standard deviations (5.2) short
        self.assertFalse(scenarios.offered_check(p, summary)["ok"])


class UserCountsTest(unittest.TestCase):
    def test_parse(self):
        with mock.patch.dict(os.environ, {"LOAD_TEST_USER_COUNTS": "SMTPSender=3, IMAPReader=0"}):
            self.assertEqual(config.user_counts(), {"SMTPSender": 3, "IMAPReader": 0})
        with mock.patch.dict(os.environ, {"LOAD_TEST_USER_COUNTS": ""}):
            self.assertIsNone(config.user_counts())
        for bad in ("SMTPSender", "SMTPSender=x", "=3", "SMTPSender=0"):
            with mock.patch.dict(os.environ, {"LOAD_TEST_USER_COUNTS": bad}), self.assertRaises(config.ConfigError):
                config.user_counts()

    def test_apply(self):
        try:
            import locustfile
        except ImportError:
            self.skipTest("Locust isn't installed")
        env = types.SimpleNamespace(user_classes=[locustfile.SMTPSender, locustfile.IMAPReader, locustfile.IMAPSignIn],
                                    parsed_options=types.SimpleNamespace(num_users=7))
        with mock.patch.dict(os.environ, {"LOAD_TEST_USER_COUNTS": "SMTPSender=3,IMAPSignIn=4"}), \
                mock.patch.object(locustfile.SMTPSender, "fixed_count", 0), \
                mock.patch.object(locustfile.IMAPSignIn, "fixed_count", 0):
            locustfile.apply_user_counts(env)
            self.assertEqual(env.user_classes, [locustfile.SMTPSender, locustfile.IMAPSignIn])
            self.assertEqual((locustfile.SMTPSender.fixed_count, locustfile.IMAPSignIn.fixed_count), (3, 4))
            env.parsed_options.num_users = 8
            with self.assertRaises(config.ConfigError):
                locustfile.apply_user_counts(env)
        with mock.patch.dict(os.environ, {"LOAD_TEST_USER_COUNTS": "Nobody=1"}), self.assertRaises(config.ConfigError):
            locustfile.apply_user_counts(env)


class ParserTest(unittest.TestCase):
    def test_cpu(self):
        a, b = samplers.parse_stat(STAT), samplers.parse_stat(STAT_LATER)
        self.assertEqual(a["steal"], 30)
        # 1000 jiffies: user 400, system 50, idle 500, iowait 0, steal 50.
        busy, steal = samplers.cpu_busy(a, b)
        self.assertAlmostEqual(busy, 0.5)
        self.assertAlmostEqual(steal, 0.05)

    def test_memory_disk_network(self):
        self.assertEqual(samplers.parse_meminfo(MEMINFO), (16384000 * 1024, 12288000 * 1024))
        # sda and nvme0n1 only: (2000 + 100) and (4000 + 300) sectors of 512 bytes.
        self.assertEqual(samplers.parse_diskstats(DISKSTATS), (2100 * 512, 4300 * 512))
        self.assertEqual(samplers.parse_net_dev(NET_DEV), (1500, 2100))

    def test_cgroups(self):
        self.assertEqual(samplers.parse_cpu_stat(CPU_STAT)["nr_throttled"], 25)
        with tempfile.TemporaryDirectory() as root:
            # cgroupfs layout, and the systemd one with underscores in the UID.
            pod = Path(root, "kubepods", "burstable", f"pod{UID}")
            Path(pod, CID).mkdir(parents=True)
            other = "11111111-2222-3333-4444-555555555555"
            spod = Path(root, "kubepods.slice", "kubepods-besteffort.slice",
                        f"kubepods-besteffort-pod{other.replace('-', '_')}.slice")
            Path(spod, f"cri-containerd-{'b' * 64}.scope").mkdir(parents=True)
            for d in (pod, Path(pod, CID)):
                Path(d, "cpu.stat").write_text(CPU_STAT)
                Path(d, "memory.current").write_text("1048576\n")
            found = samplers.find_pod_cgroups(root)
            self.assertEqual(sorted(found), sorted([UID, other]))
            self.assertEqual([c for c, _ in found[UID]], ["", CID])
            self.assertEqual([c for c, _ in found[other]], ["", "b" * 64])

            pods = {"items": [{"metadata": {"uid": UID, "namespace": "opengovmail", "name": "raven-0"},
                               "status": {"containerStatuses": [{"name": "raven", "containerID": f"containerd://{CID}",
                                                                 "restartCount": 2, "ready": True}]}}]}
            names, containers, restarts = samplers.pod_names(pods)
            self.assertEqual(restarts, [("opengovmail", "raven-0", "raven", 2, 1)])
            rows = samplers.pod_rows(found, names, containers, 1000.0)
            # The other pod isn't known to kubectl yet, and has no cpu.stat: left out.
            self.assertEqual(rows, [
                ["1000.000", "opengovmail", "raven-0", "", 5000000, 100, 25, 400000, 1048576],
                ["1000.000", "opengovmail", "raven-0", "raven", 5000000, 100, 25, 400000, 1048576]])


def node_rows(start, n, every=5.0, busy_per_sample=50, steal_per_sample=2):
    rows, j = [], {k: 0.0 for k in samplers.CPU_FIELDS}
    for i in range(n):
        rows.append({"time": start + i * every, **{f"cpu_{k}": v for k, v in j.items()},
                     "mem_total": 100.0, "mem_available": 60.0 - i, "disk_read_bytes": 1000.0 * i,
                     "disk_write_bytes": 0.0, "net_rx_bytes": 500.0 * i, "net_tx_bytes": 0.0})
        j["user"] += busy_per_sample - steal_per_sample
        j["steal"] += steal_per_sample
        j["idle"] += 100 - busy_per_sample
    return rows


class ChecksTest(unittest.TestCase):
    def test_node_summary(self):
        rows = node_rows(1000.0, 10)
        s = checks.node_summary(rows, 1000.0, 1045.0)
        self.assertAlmostEqual(s["cpu_busy"], 0.5)
        self.assertAlmostEqual(s["cpu_steal"], 0.02)
        self.assertEqual(s["memory_used_bytes"]["max"], 49.0)
        self.assertAlmostEqual(s["disk_read_bytes_per_second"], 200.0)
        self.assertIsNone(checks.node_summary(rows, 2000.0, 3000.0))

    def test_pod_summary(self):
        rows = [{"time": t, "namespace": "ns", "pod": "raven-0", "container": "raven", "usage_usec": u,
                 "nr_periods": p, "nr_throttled": th, "throttled_usec": 0.0, "memory_bytes": m}
                for t, u, p, th, m in ((0.0, 0.0, 0.0, 0.0, 5.0), (10.0, 5e6, 100.0, 30.0, 9.0))]
        [s] = checks.pod_summary(rows, 0.0, 10.0)
        self.assertEqual((s["cpu_cores"], s["throttled_share"], s["memory_max_bytes"]), (0.5, 0.3, 9.0))

    def test_container_ids_stay_text(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "pods.csv")
            with open(path, "w") as f:
                f.write("time,namespace,pod,container,usage_usec,nr_periods,nr_throttled,throttled_usec,memory_bytes\n")
                for t in (0, 10):
                    f.write(f"{t},ns,p,182603e27500,{t}000000,0,0,0,1\n{t},ns,p,raven,{t}000000,0,0,0,1\n{t},ns,p,,0,0,0,0,1\n")
            rows = checks.read_csv(path)
            self.assertEqual(rows[0]["container"], "182603e27500")
            self.assertEqual([s["container"] for s in checks.pod_summary(rows, 0.0, 10.0)][:2], ["182603e27500", "raven"])

    def test_queue(self):
        flat = [{"time": float(t), "incoming": 0.0, "active": float(t % 3), "deferred": 0.0, "hold": 0.0}
                for t in range(0, 300, 5)]
        self.assertTrue(checks.queue_check(flat, 0, 300)["ok"])
        growing = [dict(r, active=r["time"] / 10) for r in flat]   # +30 over the window
        result = checks.queue_check(growing, 0, 300)
        self.assertFalse(result["ok"])
        self.assertAlmostEqual(result["growth"], 30.0)
        self.assertIsNone(checks.queue_check(flat[:2], 0, 300))

    def test_restarts(self):
        def rows(t, restarts, pods=("raven-0",)):
            return [{"time": t, "namespace": "ns", "pod": p, "container": "c", "restarts": restarts} for p in pods]
        self.assertTrue(checks.restarts_check(rows(1.0, 0) + rows(2.0, 0) + rows(3.0, 0))["ok"])
        result = checks.restarts_check(rows(1.0, 0) + rows(3.0, 1))
        self.assertEqual(result, {"ok": False, "detail": "pods changed during the run: ns/raven-0/c restarted 1 times"})
        result = checks.restarts_check(rows(1.0, 0) + rows(3.0, 0, ("raven-1",)))
        self.assertIn("ns/raven-1/c started during the run", result["detail"])
        self.assertIn("ns/raven-0/c stopped during the run", result["detail"])
        self.assertIsNone(checks.restarts_check(rows(1.0, 0)))

    def test_validity(self):
        good = {"cpu_busy": 0.4, "cpu_steal": 0.01}
        self.assertEqual(checks.validity(good, good, [], 0.8, 1.0), (True, []))
        valid, reasons = checks.validity({"cpu_busy": 0.75, "cpu_steal": 0}, {"cpu_busy": 0.9, "cpu_steal": 0.30},
                                         [{"pod": "x"}], 6.0, 12.0)
        self.assertFalse(valid)
        self.assertEqual(len(reasons), 4)   # 30% steal is noted, not a reason
        self.assertFalse([r for r in reasons if "steal" in r])
        self.assertEqual(checks.validity(good, good, [], 0.8, None), (True, []))   # clocks not measured
        noisy = {"cpu_busy": 0.4, "cpu_steal": 0.11}
        self.assertEqual(checks.validity(good, noisy, [], 0.8, 1.0), (True, []))
        self.assertIn("11.0%", checks.steal_notes(noisy)[0])
        self.assertEqual(checks.steal_notes(good), [])
        self.assertFalse(checks.validity(None, good, [], None, None)[0])

    def test_chrony(self):
        text = "Reference ID    : C0A80001 (ntp)\nSystem time     : 0.000812345 seconds slow of NTP time\n"
        self.assertAlmostEqual(checks.chrony_offset_ms(text), 0.812345)
        self.assertIsNone(checks.chrony_offset_ms("506 Cannot talk to daemon"))


class ServerTest(unittest.TestCase):
    def test_image_pulls(self):
        events = {"items": [
            {"reason": "Pulling", "lastTimestamp": "2026-12-14T10:00:30Z", "message": "Pulling image x",
             "involvedObject": {"namespace": "ns", "name": "raven-0"}},
            {"reason": "Pulled", "lastTimestamp": "2026-12-14T10:00:40Z", "message": "already present on machine",
             "involvedObject": {"namespace": "ns", "name": "raven-0"}},
            {"reason": "Pulling", "lastTimestamp": "2026-12-14T09:00:00Z", "involvedObject": {}}]}
        since = 1797242400.0   # 2026-12-14T10:00:00Z
        self.assertEqual([p["pod"] for p in server.image_pulls(events, since)], ["raven-0"])

    def test_raven_bounces(self):
        log = (
            "Dec 15 17:37:01 mail postfix/lmtp[4897]: 84CD32E02B2: to=<a@example.com>, relay=raven[12.34.56.78]:24, "
            "delay=1.4, dsn=5.3.0, status=bounced (host raven[12.34.56.78] said: 550 5.3.0 Delivery failed for "
            "<a@example.com>: failed to add message to mailbox: UNIQUE constraint failed: message_mailbox.mailbox_id, "
            "message_mailbox.uid (in reply to end of DATA command))\n"
            "Dec 15 17:37:02 mail postfix/lmtp[4898]: 94CD32E02B2: to=<b@example.com>, relay=raven[12.34.56.78]:24, "
            "dsn=5.1.1, status=bounced (host raven[12.34.56.78] said: 550 5.1.1 No such user)\n"
            "Dec  5 17:37:03 mail postfix/smtp[4899]: A4CD32E02B2: to=<c@example.net>, relay=none, status=bounced (x)\n"
            "Dec 15 17:00:00 mail postfix/lmtp[4890]: B4CD32E02B2: to=<d@example.com>, relay=raven[12.34.56.78]:24, "
            "status=bounced (host raven said: 550 5.3.0 database is locked)\n")
        since = 1797356000.0  # 2026-12-15 17:33:20 UTC
        found = server.raven_bounces(log, since, 2026)
        self.assertEqual([(b["recipient"], b["defect"]) for b in found],
                         [("a@example.com", "UNIQUE constraint failed"), ("b@example.com", None)])
        self.assertEqual(found[0]["time"], 1797356221.0)

    def test_cpu_model(self):
        self.assertEqual(server.cpu_model("processor : 0\nmodel name\t: AMD EPYC 7543P\n"), "AMD EPYC 7543P")

    def test_stop_keeps_saved_replicas(self):
        # A stop that wasn't followed by a start must not overwrite the real counts with zeros.
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(server, "STATE", Path(d)), mock.patch.object(server, "REPLICAS", Path(d, "r.json")), \
                mock.patch.object(server, "sh", return_value="") as sh, \
                mock.patch.object(server, "running_pods", return_value=[]):
            Path(d, "r.json").write_text(json.dumps([{"kind": "deployment", "name": "raven", "replicas": 1}]))
            with mock.patch.object(server, "workloads", side_effect=AssertionError("read the live counts")):
                server.stop("ns")
            server.start("ns")
            self.assertFalse(Path(d, "r.json").exists())
            commands = [c.args[0] for c in sh.call_args_list]
            self.assertIn(["kubectl", "scale", "deployment", "raven", "-n", "ns", "--replicas=0"], commands)
            self.assertIn(["kubectl", "scale", "deployment", "raven", "-n", "ns", "--replicas=1"], commands)


def summary(p95=1000.0, valid=True, ok=True):
    return {"metrics": {"send": {"p95_waited_ms": p95, "per_hour": 3600.0}},
            "errors": {"failures": 0, "operations": 10000, "rate": 0.0}, "lost": 0, "late": {"share": 0.0},
            "drift": 0.0, "p95_trend": {}, "validity": {"valid": valid, "reasons": [] if valid else ["steal"]},
            "checks": {name: {"ok": ok, "detail": "x"} for name in analyze.CAMPAIGN_CHECKS}}


class LostTest(unittest.TestCase):
    def test_only_unexplained_losses_fail(self):
        runs = [summary() for _ in range(5)]
        runs[1]["lost"], runs[1]["lost_explained"] = 1, 1
        lv = analyze.analyze_level(runs, "mail-flow", 1000)
        self.assertEqual((lv["verdict"], lv["lost"], lv["lost_explained"]), ("pass", 1, 1))
        runs[3]["lost"] = 2  # no explanation
        runs[1]["lost_explained"] = 3  # more bounces than losses explain only the losses
        lv = analyze.analyze_level(runs, "mail-flow", 1000)
        self.assertEqual(lv["reasons"], ["2 messages were lost"])
        self.assertEqual(lv["lost_explained"], 1)


class DriftTest(unittest.TestCase):
    def test_drift_allows_for_chance(self):
        # 340 operations a minute for 5 minutes: chance alone gives about 20%.
        self.assertAlmostEqual(analyze.drift_noise(1700, 300), 0.206, places=3)
        self.assertEqual(analyze.drift_noise(1700, 59), 0.0)
        runs = [summary() for _ in range(5)]
        for r in runs:
            r["window"] = {"seconds": 300}
            r["errors"]["operations"] = 1700
        runs[0]["drift"] = 0.10
        self.assertEqual(analyze.analyze_level(runs, "imap-sessions", 150)["reasons"], [])
        runs[0]["drift"] = 0.25
        self.assertEqual(analyze.analyze_level(runs, "imap-sessions", 150)["reasons"],
                         ["run 1: throughput drifted 25%"])
        # At high volume the 5% floor applies.
        runs[0]["errors"]["operations"], runs[0]["window"]["seconds"], runs[0]["drift"] = 10**6, 900, 0.06
        self.assertEqual(analyze.analyze_level(runs, "imap-sessions", 150)["reasons"],
                         ["run 1: throughput drifted 6%"])


class FakeExecute:
    """Writes run.json as execute() does, from a list of summaries to return."""

    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def __call__(self, cfg, scenario, kind, load, run_dir):
        self.calls.append((kind, load, run_dir.name))
        result = self.results.pop(0)
        run_dir.mkdir(parents=True)
        (run_dir / "run.json").write_text(json.dumps(result))
        return result


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = types.SimpleNamespace(out=Path(self.tmp.name))
        self.log = mock.patch.object(run, "log")
        self.log.start()

    def tearDown(self):
        self.log.stop()
        self.tmp.cleanup()

    def test_invalid_runs_are_repeated_and_kept(self):
        fake = FakeExecute([summary(valid=False), summary()])
        runner = run.Runner(self.cfg, fake)
        runner.get("mail-flow", "step", 6000, 1)
        level = self.cfg.out / "mail-flow" / "step-6000"
        self.assertEqual(sorted(p.name for p in level.iterdir()), ["run-01", "run-01.invalid-1"])
        runner.get("mail-flow", "step", 6000, 1)   # from disk this time
        self.assertEqual(len(fake.calls), 2)

    def test_gives_up(self):
        runner = run.Runner(self.cfg, FakeExecute([summary(valid=False)] * run.MAX_ATTEMPTS))
        with self.assertRaises(run.CampaignError):
            runner.get("mail-flow", "step", 6000, 1)

    def test_confirm_stops_at_five_steady_runs(self):
        fake = FakeExecute([summary()] * 10)
        lv = run.Runner(self.cfg, fake).confirm("mail-flow", 6000)
        self.assertEqual((lv["runs"], lv["verdict"], lv["stopping"]), (5, "pass", "enough"))
        self.assertTrue((self.cfg.out / "mail-flow" / "confirm-6000" / "level.json").exists())

    def test_confirm_stops_early_on_a_failure_more_runs_cant_fix(self):
        fake = FakeExecute([summary(), summary(2500.0)] + [summary()] * 8)
        lv = run.Runner(self.cfg, fake).confirm("mail-flow", 6000)
        self.assertEqual((lv["runs"], lv["verdict"]), (2, "fail"))

    def test_confirm_adds_runs_while_wide(self):
        values = [1000, 1400, 1000, 1400, 1000, 1400, 1000, 1400, 1000, 1400]
        lv = run.Runner(self.cfg, FakeExecute([summary(v) for v in values])).confirm("mail-flow", 6000)
        self.assertEqual((lv["runs"], lv["stopping"]), (10, "high variance"))


class FakeRunner:
    """Passes every load up to step_cap in steps and bisections, and up to confirm_cap in confirmations."""

    def __init__(self, step_cap, confirm_cap):
        self.step_cap, self.confirm_cap = step_cap, confirm_cap
        self.calls = []

    def level(self, scenario, kind, load, runs):
        self.calls.append((kind, load))
        return {"verdict": "pass" if load <= self.step_cap else "fail", "reasons": []}

    def confirm(self, scenario, load):
        self.calls.append(("confirm", load))
        ok = load <= self.confirm_cap
        return {"verdict": "pass" if ok else "fail", "runs": 5, "stopping": "enough", "reasons": [] if ok else ["x"]}


class SearchTest(unittest.TestCase):
    def test_round_load(self):
        self.assertEqual([search.round_load(x) for x in (10125, 6750, 8257.4, 1.234, 45)], [10100, 6750, 8260, 1.23, 45])

    def test_search(self):
        r = FakeRunner(7000, 7000)
        result = search.search(r, "mail-flow", 3000)
        # Steps 3000, 4500, 6750 pass, 10100 fails; bisections at sqrt(6750 * 10100) and
        # sqrt(6750 * 8260) both fail; 6750 is confirmed.
        self.assertEqual(r.calls, [("step", 3000), ("step", 4500), ("step", 6750), ("step", 10100),
                                   ("bisect", 8260), ("bisect", 7470), ("confirm", 6750)])
        self.assertEqual(result["capacity"], 6750)

    def test_step_down(self):
        r = FakeRunner(7000, 6500)
        result = search.search(r, "mail-flow", 3000)
        self.assertEqual(r.calls[-2:], [("confirm", 6750), ("confirm", 6080)])
        self.assertEqual(result["capacity"], 6080)
        self.assertEqual([c["verdict"] for c in result["confirmations"]], ["fail", "pass"])

    def test_bad_start(self):
        with self.assertRaises(run.CampaignError):
            search.search(FakeRunner(100, 100), "mail-flow", 3000)
        with self.assertRaises(run.CampaignError):
            search.search(FakeRunner(1e12, 1e12), "mail-flow", 3000)

    def test_whole_sessions(self):
        # Steps 50, 75, 112 pass and 168 fails; bisections at 137, which fails,
        # and 124, which passes.
        r = FakeRunner(130, 130)
        self.assertEqual(search.search(r, "imap-sessions", 50)["capacity"], 124)
        self.assertTrue(all(isinstance(load, int) for _, load in r.calls))


class CampaignTest(unittest.TestCase):
    def test_matrix(self):
        m = campaign.load_matrix(HERE / "matrix-phase1.toml")
        self.assertEqual(m["profile"], "4cpu-16gb")
        self.assertEqual([s["name"] for s in m["scenarios"]], list(scenarios.SCENARIOS))
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
            f.write('profile = "x"\n[[scenarios]]\nname = "burst"\nstart = 1\n')
        try:
            with self.assertRaises(run.CampaignError):
                campaign.load_matrix(f.name)
        finally:
            os.unlink(f.name)

    def test_chart_levels(self):
        with tempfile.TemporaryDirectory() as d:
            for kind, load, runs in (("step", 3000, 1), ("step", 4500, 1), ("bisect", 4500, 1), ("confirm", 4500, 6)):
                p = Path(d, "mail-flow", f"{kind}-{load}")
                p.mkdir(parents=True)
                (p / "level.json").write_text(json.dumps({"load": load, "runs": runs, "kind": kind}))
            levels = campaign.chart_levels(d, "mail-flow")
            self.assertEqual([(lv["load"], lv["kind"]) for lv in levels], [(3000, "step"), (4500, "confirm")])


if __name__ == "__main__":
    unittest.main()
