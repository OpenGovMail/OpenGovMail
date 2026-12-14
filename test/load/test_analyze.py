# test_analyze.py - Unit tests for analyze.py, with values computed by hand. Run: python3 -m unittest -v
import csv
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

import analyze as a
from reporting import RAW_COLUMNS


class StatisticsTest(unittest.TestCase):
    def test_t_interval(self):
        # mean 3, s = sqrt(2.5) = 1.5811, t(0.975, 4) = 2.776: 2.776 * 1.5811 / sqrt(5) = 1.963
        mean, h = a.t_interval([1, 2, 3, 4, 5])
        self.assertEqual(mean, 3)
        self.assertAlmostEqual(h, 1.963, places=3)
        self.assertEqual(a.t_interval([7]), (7, None))
        self.assertEqual(a.t975(9), 2.262)
        self.assertEqual(a.t975(35), 2.021)  # the next larger table entry
        self.assertEqual(a.t975(500), 1.960)

    def test_wilson(self):
        # 0 in 100: upper bound z^2 / (n + z^2) = 3.8415 / 103.8415
        low, high = a.wilson(0, 100)
        self.assertEqual(low, 0.0)
        self.assertAlmostEqual(high, 0.0370, places=4)
        low, high = a.wilson(5, 100)
        self.assertAlmostEqual(low, 0.0215, places=4)
        self.assertAlmostEqual(high, 0.1118, places=4)

    def test_percentile_matches_numpy(self):
        # numpy.percentile(range(1, 11), 95) == 9.55; numpy.percentile([15, 20, 35, 40, 50], 95) == 48.0
        self.assertAlmostEqual(a.percentile(list(range(1, 11)), 95), 9.55)
        self.assertAlmostEqual(a.percentile([50, 15, 40, 35, 20], 95), 48.0)
        self.assertEqual(a.percentile([50, 15, 40, 35, 20], 50), 35)
        self.assertEqual(a.percentile([4], 99), 4)
        self.assertIsNone(a.percentile([], 95))

    def test_chi_square(self):
        # Table values: the 0.95 quantiles of chi-square with 1, 4 and 10 degrees of freedom,
        # and the 0.05 quantile with 3, which uses the series branch.
        self.assertAlmostEqual(a.chi2_sf(3.841459, 1), 0.05, places=5)
        self.assertAlmostEqual(a.chi2_sf(9.487729, 4), 0.05, places=5)
        self.assertAlmostEqual(a.chi2_sf(18.307038, 10), 0.05, places=5)
        self.assertAlmostEqual(a.chi2_sf(0.351846, 3), 0.95, places=5)
        self.assertEqual(a.chi2_sf(0, 3), 1.0)

    def test_homogeneity(self):
        self.assertEqual(a.homogeneity([5, 5], [100, 100]), 1.0)
        self.assertEqual(a.homogeneity([0, 0], [100, 100]), 1.0)
        # p = 0.1; each run is 10 from its expected 10: 2 * 100 / (100 * 0.1 * 0.9) = 22.2 with 1 df
        self.assertLess(a.homogeneity([0, 20], [100, 100]), 1e-5)

    def test_mser5_finds_the_warm_up(self):
        series = [100] * 20 + [10, 11, 9, 10, 10] * 20
        self.assertEqual(a.mser5(series), 20)
        self.assertEqual(a.mser5([10, 11, 9, 10, 10] * 20), 0)

    def test_slope(self):
        self.assertAlmostEqual(a.slope([1, 2, 3]), 1.0)
        self.assertEqual(a.slope([5]), 0.0)


def row(started, kind, name, ms, ok=True, late_ms=0.0, error_class=""):
    return {"started": started, "type": kind, "name": name, "ms": ms, "late_ms": late_ms,
            "bytes": 0, "ok": ok, "error_class": error_class}


class RunTest(unittest.TestCase):
    def setUp(self):
        t0 = 1_700_000_000.0
        self.rows = [row(t0, "SMTP", "send", 99999)]  # warm-up, outside the window
        # 100 s window from t0 + 10: sends taking 100..199 ms, one per second
        for i in range(100):
            self.rows.append(row(t0 + 10 + i, "SMTP", "connect", 5))
            self.rows.append(row(t0 + 10 + i, "SMTP", "send", 100 + i))
        self.rows.append(row(t0 + 50, "SMTP", "connect", 3, ok=False, error_class="rate_limited"))
        self.rows.append(row(t0 + 50, "SMTP", "send", 3, ok=False, error_class="rate_limited"))
        self.rows.append(row(t0 + 60, "INBOUND", "delivery", 60000, ok=False, error_class="lost"))
        self.rows.append(row(t0 + 70, "IMAP", "fetch_body", 400, late_ms=2000))
        self.rows.append(row(t0 + 200, "SMTP", "send", 99999))  # after the window
        self.result = a.analyze_run(self.rows, skip=10, duration=100)

    def test_window_and_percentiles(self):
        send = self.result["metrics"]["send"]
        self.assertEqual(send["count"], 101)
        self.assertEqual(send["failures"], 1)
        # 100 successes, 100..199: p95 at h = 99 * 0.95 = 94.05 -> 194.05
        self.assertAlmostEqual(send["p95_ms"], 194.05)
        self.assertTrue(send["meets_target"])
        self.assertAlmostEqual(self.result["window"]["seconds"], 99)

    def test_waited_time_includes_lateness(self):
        fetch = self.result["metrics"]["fetch"]
        self.assertEqual((fetch["p95_ms"], fetch["p95_waited_ms"]), (400, 2400))
        self.assertFalse(fetch["meets_target"])

    def test_errors_count_each_operation_once(self):
        errors = self.result["errors"]
        # 101 sends, 1 delivery, 1 fetch; the SMTP steps don't count
        self.assertEqual((errors["operations"], errors["failures"]), (103, 2))
        self.assertEqual(errors["by_class"], {"rate_limited": 1, "lost": 1})
        self.assertEqual(self.result["lost"], 1)
        self.assertEqual(self.result["late"]["count"], 1)

    def test_p95_trend_needs_enough_requests(self):
        self.assertEqual(self.result["p95_trend"], {})  # 50 sends in each half
        t0 = 1_700_000_000.0
        rows = [row(t0 + i / 4, "SMTP", "send", 100 if i < 400 else 150) for i in range(800)]
        result = a.analyze_run(rows, skip=0, duration=200)
        self.assertAlmostEqual(result["p95_trend"]["send"], 0.5)
        self.assertEqual(result["p95_halves"]["send"], {"first_ms": 100, "second_ms": 150})

    def test_empty_window(self):
        with self.assertRaises(a.AnalysisError):
            a.analyze_run(self.rows, skip=1000, duration=10)


def run_summary(p95_ms, per_hour=3600.0, failures=0, operations=10000, lost=0, late=0.0, drift=0.0):
    return {"metrics": {"send": {"p95_waited_ms": p95_ms, "per_hour": per_hour}},
            "errors": {"failures": failures, "operations": operations, "rate": failures / operations},
            "lost": lost, "late": {"share": late}, "drift": drift, "p95_trend": {}}


class LevelTest(unittest.TestCase):
    def test_trend_counts_only_near_the_target(self):
        def runs(second_ms):
            r = run_summary(1000)
            r["p95_trend"] = {"send": 0.5}
            r["p95_halves"] = {"send": {"first_ms": second_ms / 1.5, "second_ms": second_ms}}
            return [r] * 5
        far = a.analyze_level(runs(600))       # under half the 2 s target: chance
        self.assertFalse([x for x in far["reasons"] if "rose" in x])
        near = a.analyze_level(runs(1500))     # over half the target: the server is slowing
        self.assertTrue([x for x in near["reasons"] if "send p95 rose 50%" in x])
        old = run_summary(1000)
        old["p95_trend"] = {"send": 0.5}       # a summary from before p95_halves still fails
        self.assertTrue([x for x in a.analyze_level([old] * 5)["reasons"] if "rose" in x])

    def test_drift_allows_for_chance(self):
        # 340 operations a minute for 5 minutes: chance alone gives about 20%.
        self.assertAlmostEqual(a.drift_noise(1700, 300), 0.206, places=3)
        self.assertEqual(a.drift_noise(1700, 59), 0.0)
        runs = [run_summary(1000, operations=1700) for _ in range(5)]
        for r in runs:
            r["window"] = {"seconds": 300}
        runs[0]["drift"] = 0.10
        self.assertEqual(a.analyze_level(runs)["reasons"], [])
        runs[0]["drift"] = 0.25
        self.assertEqual(a.analyze_level(runs)["reasons"], ["run 1: throughput drifted 25%"])
        # At high volume the 5% floor applies.
        runs[0]["errors"]["operations"], runs[0]["window"]["seconds"], runs[0]["drift"] = 10**6, 900, 0.06
        self.assertEqual(a.analyze_level(runs)["reasons"], ["run 1: throughput drifted 6%"])

    def test_campaign_checks(self):
        runs = [run_summary(1000) for _ in range(5)]
        self.assertEqual(a.analyze_level(runs)["not_checked"], list(a.CAMPAIGN_CHECKS))
        ok = {name: {"ok": True, "detail": "fine"} for name in a.CAMPAIGN_CHECKS}
        for r in runs:
            r["checks"] = dict(ok)
        lv = a.analyze_level(runs)
        self.assertEqual((lv["not_checked"], lv["verdict"]), ([], "pass"))
        runs[2]["checks"]["pod restarts"] = {"ok": False, "detail": "raven restarted 1 times"}
        lv = a.analyze_level(runs)
        self.assertEqual((lv["verdict"], lv["reasons"]), ("fail", ["run 3: raven restarted 1 times"]))
        # A check only some runs have isn't judged.
        del runs[0]["checks"]["Postfix queue growth"]
        self.assertEqual(a.analyze_level(runs)["not_checked"], ["Postfix queue growth"])

    def test_pass_but_too_wide(self):
        # p95 mean 1200, s = 158.1, h = 2.776 * 158.1 / sqrt(5) = 196.3: under 2000, but 16% of the mean
        lv = a.analyze_level([run_summary(v) for v in (1000, 1100, 1200, 1300, 1400)], "mail-flow", 3600)
        send = lv["metrics"]["send"]["p95_ms"]
        self.assertAlmostEqual(send["half_width"], 196.3, places=1)
        self.assertEqual(lv["verdict"], "pass")
        self.assertEqual((lv["stopping"], lv["wide_intervals"]), ("add a run", ["send p95"]))

    def test_enough_runs(self):
        lv = a.analyze_level([run_summary(v) for v in (1190, 1200, 1210, 1200, 1200)])
        self.assertEqual((lv["verdict"], lv["stopping"]), ("pass", "enough"))
        # 0 errors in 50,000 operations: Wilson upper bound 3.8415 / 50003.8 = 0.0077%
        self.assertAlmostEqual(lv["errors"]["high"], 7.68e-5, places=6)

    def test_few_runs_and_high_variance(self):
        self.assertEqual(a.analyze_level([run_summary(1200)])["stopping"], "add a run")
        lv = a.analyze_level([run_summary(v) for v in (800, 1600) * 5])
        self.assertEqual(lv["stopping"], "high variance")

    def test_fails(self):
        cases = {
            "over its 2 s target in a run": [run_summary(v) for v in (1200, 1200, 2100, 1200, 1200)],
            "interval of send p95 reaches": [run_summary(v) for v in (1000, 1900, 1000, 1900, 1950)],
            "messages were lost": [run_summary(1200, lost=1)] + [run_summary(1200)] * 4,
            "error rate": [run_summary(1200, failures=150)] * 5,
            "started late": [run_summary(1200, late=0.01)] * 5,
            "drifted": [run_summary(1200, drift=0.08)] * 5,
        }
        for expected, runs in cases.items():
            with self.subTest(expected):
                lv = a.analyze_level(runs)
                self.assertEqual(lv["verdict"], "fail")
                self.assertTrue(any(expected in r for r in lv["reasons"]), lv["reasons"])

    def test_runs_with_different_error_rates_use_a_t_interval(self):
        lv = a.analyze_level([run_summary(1200, failures=f) for f in (0, 0, 0, 0, 40)])
        self.assertIn("Student t", lv["errors"]["method"])
        # rates 0, 0, 0, 0, 0.004: mean 0.0008, s = 0.001789, h = 2.776 * 0.001789 / sqrt(5) = 0.00222
        self.assertAlmostEqual(lv["errors"]["high"], 0.0008 + 0.00222, places=5)


def level(scenario, load, p95_ms, verdict="pass"):
    return {"scenario": scenario, "load": load, "unit": a.SCENARIOS[scenario]["unit"], "verdict": verdict,
            "stopping": "enough", "lost": 0,
            "errors": {"rate": 0.001, "low": 0.0005, "high": 0.002},
            "metrics": {k: {"p95_ms": {"mean": p95_ms, "half_width": 50.0}} for k in a.SCENARIOS[scenario]["metrics"]}}


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.levels = [level("mail-flow", 4000, 800), level("mail-flow", 6000, 1300),
                       level("mail-flow", 9000, 2500, verdict="fail"), level("outbound", 3000, 4000)]

    def test_table_uses_the_highest_passing_load(self):
        text = a.table(self.levels)
        self.assertIn("| Mail flow | 6,000 messages per hour | Sending 1.30 ± 0.05 s, Inbound delivery 1.30 ± 0.05 s |", text)
        self.assertIn("| Outbound relay | 3,000 messages per hour | Outbound delivery 4.00 ± 0.05 s |", text)
        self.assertIn("0.10% (CI 0.05% to 0.20%), 0 lost", text)

    def test_charts(self):
        text = a.charts(self.levels)
        self.assertEqual(text.count("```mermaid"), 2)  # outbound has one level: no chart
        self.assertIn("x-axis \"Messages per hour\" [4000, 6000, 9000]", text)
        self.assertIn("line [0.800, 1.300, 2.500]", text)
        self.assertIn("line [2, 2, 2]", text)
        self.assertIn('y-axis "p95 (s)" 0 --> 3\n', text)
        slow = a.charts([level("outbound", 1000, 50000), level("outbound", 2000, 120000)])
        self.assertIn('y-axis "p95 (s)" 0 --> 144\n', slow)  # not 1.4e+02

    def test_update_markers_only_touches_the_block(self):
        doc = "Intro\n<!-- capacity:4cpu-16gb:start -->\nold\n<!-- capacity:4cpu-16gb:end -->\nOutro\n"
        new, n = a.update_markers(doc, "4cpu-16gb", "| new |")
        self.assertEqual(n, 1)
        self.assertEqual(new, "Intro\n<!-- capacity:4cpu-16gb:start -->\n| new |\n<!-- capacity:4cpu-16gb:end -->\nOutro\n")
        self.assertEqual(a.update_markers(new, "4cpu-16gb", "| new |")[0], new)
        self.assertEqual(a.update_markers(doc, "2cpu-4gb", "x")[1], 0)


class CommandLineTest(unittest.TestCase):
    def test_run_level_report(self):
        with tempfile.TemporaryDirectory() as d:
            raw = os.path.join(d, "raw")
            os.mkdir(raw)
            with open(os.path.join(raw, "requests-1.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(RAW_COLUMNS)
                for i in range(200):
                    w.writerow([1_700_000_000 + i, "SMTPSender", "SMTP", "send", 100 + i % 10, "0.5",
                                4096, 1, "", "", ""])
            runs = []
            for r in range(5):
                out = os.path.join(d, f"run{r}.json")
                self.assertEqual(a.main(["run", raw, "--skip", "20", "--duration", "120", "-o", out]), 0)
                runs.append(out)
            lv = os.path.join(d, "level.json")
            self.assertEqual(a.main(["level", *runs, "--scenario", "mail-flow", "--load", "3600", "-o", lv]), 0)
            with open(lv) as f:
                result = json.load(f)
            self.assertEqual((result["verdict"], result["stopping"], result["unit"]),
                             ("pass", "enough", "messages per hour"))
            doc = os.path.join(d, "README.md")
            with open(doc, "w") as f:
                f.write("<!-- capacity:4cpu-16gb:start -->\n<!-- capacity:4cpu-16gb:end -->\n")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(a.main(["report", lv, "--profile", "4cpu-16gb", "--update-docs", doc]), 0)
            with open(doc) as f:
                self.assertIn("| Mail flow | 3,600 messages per hour |", f.read())
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(a.main(["report", lv, "--profile", "2cpu-4gb", "--update-docs", doc]), 1)


if __name__ == "__main__":
    unittest.main()
