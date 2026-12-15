#!/usr/bin/env python3
# analyze.py - Statistics for load test runs, load levels and the capacity report
"""
Turns the raw request logs into capacity numbers with 95% confidence intervals.

  run     Statistics for one run, over its steady window, from its raw logs.
  level   Combines the runs at one load into intervals, a verdict and the
          stopping rule.
  report  Builds the capacity tables and charts from levels, and with
          --update-docs writes them between <!-- capacity:... --> markers.

Each run is one sample: requests inside a run depend on each other, so the
intervals come from the spread between runs, not from pooled requests. Only
the Python standard library is used. README.md describes the method.
"""
import argparse
import csv
import glob
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict

# Service level objectives: the p95 of each metric must stay under its target,
# in milliseconds. A metric is the requests of the given (type, name) pairs.
SLOS = {
    "receive": {"label": "Inbound delivery", "requests": [("INBOUND", "delivery")], "target_ms": 5000},
    "send": {"label": "Sending", "requests": [("SMTP", "send")], "target_ms": 2000},
    "send_remote": {"label": "Outbound delivery", "requests": [("OUTBOUND", "delivery")], "target_ms": 10000},
    "login": {"label": "Sign-in", "requests": [("IMAP", "login")], "target_ms": 1000},
    "fetch": {"label": "FETCH", "requests": [("IMAP", "fetch_headers"), ("IMAP", "fetch_body"),
                                              ("IMAP", "fetch_new")], "target_ms": 1000},
}
MAX_ERROR_RATE = 0.01    # errors, including rate limits, under 1%
MAX_LATE_SHARE = 0.005   # under 0.5% of requests start late
LATE_MS = 1000           # a request that starts more than this late is late
MAX_DRIFT = 0.05         # throughput changes under 5% across the window...
DRIFT_SIGMAS = 3         # ...or by no more than 3 standard deviations of what chance gives at that volume
MAX_P95_TREND = 0.20     # p95 changes under 20% between the window's halves...
TREND_TARGET_SHARE = 0.5  # ...or the second half's p95 stays under half the target: chance rises far below it don't count
MIN_TREND_COUNT = 100    # successful requests needed in each half to judge the trend
MIN_RUNS, MAX_RUNS = 5, 10
# Checks the raw logs can't make. The campaign scripts add them to each run's
# summary under "checks", as {"ok": bool, "detail": str}.
CAMPAIGN_CHECKS = ("offered load delivered", "Postfix queue growth", "pod restarts")
PRECISION = 0.10         # the stopping rule: each interval within 10% of its mean
Z = 1.959964             # 95%, for Wilson intervals

# One row per user-visible operation, for the error rate. A failed SMTP step is
# also reported on send or session, so only those rows count for a session.
SESSION_ROWS = {("SMTP", "send"), ("OUTBOUND", "send"), ("INBOUND", "session")}
STEP_ROWS = {("SMTP", n) for n in ("connect", "starttls", "auth", "data")} | \
            {("OUTBOUND", n) for n in ("connect", "starttls", "auth", "data")} | \
            {("INBOUND", n) for n in ("connect", "starttls", "data")}

# How the report shows each scenario: its load unit and the metrics in its row.
SCENARIOS = {
    "mail-flow": {"label": "Mail flow", "unit": "messages per hour", "metrics": ["send", "receive"]},
    "imap-sessions": {"label": "Mail apps over IMAP", "unit": "concurrent users", "metrics": ["login", "fetch"]},
    "outbound": {"label": "Outbound relay", "unit": "messages per hour", "metrics": ["send_remote"]},
    "signin": {"label": "Sign-in rate", "unit": "sign-ins per minute", "metrics": ["login"]},
}

# Student t, two-sided 95% (0.975 quantile), by degrees of freedom.
_T975 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262,
         10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131, 16: 2.120, 17: 2.110,
         18: 2.101, 19: 2.093, 20: 2.086, 21: 2.080, 22: 2.074, 23: 2.069, 24: 2.064, 25: 2.060,
         26: 2.056, 27: 2.052, 28: 2.048, 29: 2.045, 30: 2.042, 40: 2.021, 60: 2.000, 120: 1.980}


class AnalysisError(Exception):
    pass


# ---------------------------------------------------------------- statistics

def percentile(values, p):
    """The p-th percentile (0 to 100) with linear interpolation, as numpy's default."""
    if not values:
        return None
    xs = sorted(values)
    h = (len(xs) - 1) * p / 100
    lo = math.floor(h)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (h - lo) * (xs[hi] - xs[lo])


def t975(df):
    if df < 1:
        raise ValueError("a t interval needs at least 2 values")
    if df in _T975:
        return _T975[df]
    for k in sorted(_T975):
        if k > df:
            return _T975[k]  # the next larger table entry, slightly conservative
    return 1.960


def t_interval(values):
    """(mean, half-width) of a Student t 95% interval; half-width None for one value."""
    n = len(values)
    mean = sum(values) / n
    if n < 2:
        return mean, None
    sd = math.sqrt(sum((v - mean) ** 2 for v in values) / (n - 1))
    return mean, t975(n - 1) * sd / math.sqrt(n)


def wilson(failures, n, z=Z):
    """(low, high) of the Wilson score interval for failures out of n."""
    if n == 0:
        return 0.0, 1.0
    p = failures / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z / denom * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, centre - half), min(1.0, centre + half)


def _gamma_q(a, x):
    """Regularized upper incomplete gamma Q(a, x)."""
    if x <= 0:
        return 1.0
    gln = math.lgamma(a)
    if x < a + 1:  # series for P, then Q = 1 - P
        term = total = 1 / a
        ap = a
        for _ in range(1000):
            ap += 1
            term *= x / ap
            total += term
            if abs(term) < abs(total) * 1e-15:
                break
        return max(0.0, 1 - total * math.exp(-x + a * math.log(x) - gln))
    # continued fraction (Lentz)
    tiny = 1e-300
    b = x + 1 - a
    c = 1 / tiny
    d = 1 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = tiny if abs(d) < tiny else d
        c = b + an / c
        c = tiny if abs(c) < tiny else c
        d = 1 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-15:
            break
    return math.exp(-x + a * math.log(x) - gln) * h


def chi2_sf(x, df):
    """P(X >= x) for a chi-square distribution with df degrees of freedom."""
    return _gamma_q(df / 2, x / 2)


def homogeneity(failures, totals):
    """
    p-value of a chi-square test that the runs share one error rate. 1.0 when
    there are no errors, or no failures to compare.
    """
    n, f = sum(totals), sum(failures)
    if len(totals) < 2 or f == 0 or f == n:
        return 1.0
    p = f / n
    stat = sum((fi - ni * p) ** 2 / (ni * p * (1 - p)) for fi, ni in zip(failures, totals) if ni)
    return chi2_sf(stat, len(totals) - 1)


def mser5(series):
    """
    The number of leading values to drop as warm-up, by MSER-5: batch means of
    5, then the truncation that minimises the variance of what's left divided
    by its length. Looks at most at the first half.
    """
    batches = [sum(series[i:i + 5]) / 5 for i in range(0, len(series) - 4, 5)]
    if len(batches) < 4:
        return 0
    best, best_d = None, 0
    for d in range(len(batches) // 2 + 1):
        rest = batches[d:]
        m = sum(rest) / len(rest)
        stat = sum((b - m) ** 2 for b in rest) / len(rest) ** 2
        if best is None or stat < best:
            best, best_d = stat, d
    return best_d * 5


def drift_noise(operations, seconds):
    """
    The drift that chance alone can give, DRIFT_SIGMAS standard deviations of
    it, for a run with this many operations in a window this long. Each
    minute's count varies about as a Poisson count does, so the fitted slope
    has a standard error of sqrt(mean / sum of (i - mean i)^2).
    """
    minutes = max(1, int(seconds // 60))
    mean_rate = operations / minutes
    if minutes < 2 or not mean_rate:
        return 0.0
    sxx = minutes * (minutes * minutes - 1) / 12
    return DRIFT_SIGMAS * math.sqrt(mean_rate / sxx) * (minutes - 1) / mean_rate


def slope(ys):
    """Least-squares slope of ys against 0, 1, 2, ..."""
    n = len(ys)
    if n < 2:
        return 0.0
    mx, my = (n - 1) / 2, sum(ys) / n
    sxx = sum((i - mx) ** 2 for i in range(n))
    return sum((i - mx) * (y - my) for i, y in enumerate(ys)) / sxx


# ---------------------------------------------------------------- one run

def read_raw(paths):
    rows = []
    for path in paths:
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                try:
                    rows.append({
                        "started": float(row["started"]), "type": row["type"], "name": row["name"],
                        "ms": float(row["response_ms"]), "late_ms": float(row["late_ms"] or 0),
                        "bytes": int(float(row["bytes"] or 0)), "ok": row["ok"] == "1",
                        "error_class": row["error_class"],
                    })
                except (KeyError, ValueError) as e:
                    raise AnalysisError(f"{path} isn't a raw request log: {e}") from None
    if not rows:
        raise AnalysisError("The raw logs have no requests.")
    return rows


def latency_stats(rows):
    """Percentiles of the response time, and of the time a user waited (response plus lateness)."""
    ok = [r for r in rows if r["ok"]]
    ms = [r["ms"] for r in ok]
    waited = [r["ms"] + r["late_ms"] for r in ok]
    return {
        "count": len(rows), "failures": len(rows) - len(ok),
        "p50_ms": percentile(ms, 50), "p95_ms": percentile(ms, 95), "p99_ms": percentile(ms, 99),
        "p95_waited_ms": percentile(waited, 95),
    }


def analyze_run(rows, skip=300.0, duration=900.0, start=None):
    """Statistics for the requests that started in the steady window."""
    first = min(r["started"] for r in rows)
    begin = start if start is not None else first + skip
    end = begin + duration
    window = [r for r in rows if begin <= r["started"] < end]
    if not window:
        raise AnalysisError(f"No request started in the window {begin:.0f} to {end:.0f}. "
                            "Check --skip and --duration against the run's length.")
    seconds = min(end, max(r["started"] for r in window)) - begin
    seconds = max(seconds, 1.0)

    by_op = defaultdict(list)
    for r in window:
        by_op[(r["type"], r["name"])].append(r)
    operations = {}
    for (kind, name), rs in sorted(by_op.items()):
        stats = latency_stats(rs)
        stats["per_second"] = len(rs) / seconds
        operations[f"{kind} {name}"] = stats

    metrics = {}
    for key, slo in SLOS.items():
        rs = [r for pair in slo["requests"] for r in by_op.get(pair, [])]
        if rs:
            stats = latency_stats(rs)
            stats["per_hour"] = len(rs) / seconds * 3600
            stats["target_ms"] = slo["target_ms"]
            # The objective is on what the user waited, so a slow server can't hide behind lateness.
            stats["meets_target"] = stats["p95_waited_ms"] is not None and stats["p95_waited_ms"] < slo["target_ms"]
            metrics[key] = stats

    counted = [r for r in window if (r["type"], r["name"]) not in STEP_ROWS]
    lost = [r for r in window if r["error_class"] == "lost"]
    failures = [r for r in counted if not r["ok"]]
    late = [r for r in counted if r["late_ms"] > LATE_MS]

    # Drift: change in throughput per minute across the window, against the mean.
    minutes = max(1, int(seconds // 60))
    per_minute = [0] * minutes
    for r in counted:
        i = int((r["started"] - begin) // 60)
        if i < minutes:
            per_minute[i] += 1
    mean_rate = sum(per_minute) / minutes
    drift = abs(slope(per_minute)) * (minutes - 1) / mean_rate if mean_rate and minutes > 1 else 0.0

    trends, halves = {}, {}
    half = begin + seconds / 2
    for key, slo in SLOS.items():
        rs = [r for pair in slo["requests"] for r in by_op.get(pair, []) if r["ok"]]
        first_half = [r["ms"] for r in rs if r["started"] < half]
        second_half = [r["ms"] for r in rs if r["started"] >= half]
        if min(len(first_half), len(second_half)) < MIN_TREND_COUNT:
            continue  # the p95 of a few requests is noise
        a, b = percentile(first_half, 95), percentile(second_half, 95)
        halves[key] = {"first_ms": a, "second_ms": b}
        if a:
            trends[key] = (b - a) / a

    # Warm-up check on all rows from the start of the run, by 10 s throughput.
    buckets = defaultdict(int)
    for r in rows:
        if (r["type"], r["name"]) not in STEP_ROWS:
            buckets[int((r["started"] - first) // 10)] += 1
    series = [buckets[i] for i in range(max(buckets) + 1)] if buckets else []

    return {
        "window": {"start": begin, "end": end, "seconds": seconds},
        "operations": operations,
        "metrics": metrics,
        "errors": {"operations": len(counted), "failures": len(failures),
                   "rate": len(failures) / len(counted) if counted else 0.0,
                   "by_class": dict(Counter(r["error_class"] for r in failures))},
        "lost": len(lost),
        "late": {"count": len(late), "share": len(late) / len(counted) if counted else 0.0,
                 "threshold_ms": LATE_MS},
        "drift": drift,
        "p95_trend": trends,
        "p95_halves": halves,
        "warmup_mser5_seconds": mser5(series) * 10,
    }


# ---------------------------------------------------------------- one load level

def analyze_level(runs, scenario=None, load=None, unit=None):
    """Combine run summaries at one load into intervals, a verdict and the stopping rule."""
    if not runs:
        raise AnalysisError("A level needs at least one run.")
    reasons, wide = [], []
    keys = sorted(set().union(*(r["metrics"] for r in runs)))
    metrics = {}
    for key in keys:
        present = [r["metrics"][key] for r in runs if key in r["metrics"]]
        if len(present) < len(runs):
            reasons.append(f"{key} is missing from some runs")
        p95s = [m["p95_waited_ms"] for m in present if m["p95_waited_ms"] is not None]
        if not p95s:
            continue
        mean, h = t_interval(p95s)
        rate_mean, rate_h = t_interval([m["per_hour"] for m in present])
        target = SLOS[key]["target_ms"]
        high = mean + h if h is not None else max(p95s)
        entry = {
            "p95_ms": {"mean": mean, "half_width": h, "high": high, "runs": p95s},
            "per_hour": {"mean": rate_mean, "half_width": rate_h},
            "target_ms": target,
        }
        metrics[key] = entry
        if any(v >= target for v in p95s):
            reasons.append(f"{key} p95 is over its {target / 1000:g} s target in a run")
        elif high >= target:
            reasons.append(f"the 95% interval of {key} p95 reaches its {target / 1000:g} s target")
        for name, (m, hw) in (("p95", (mean, h)), ("throughput", (rate_mean, rate_h))):
            if hw is None or (m and hw > PRECISION * m):
                wide.append(f"{key} {name}")

    failures = [r["errors"]["failures"] for r in runs]
    totals = [r["errors"]["operations"] for r in runs]
    p_same = homogeneity(failures, totals)
    if p_same >= 0.05:
        low, high = wilson(sum(failures), sum(totals))
        rate = sum(failures) / sum(totals) if sum(totals) else 0.0
        method = "Wilson, runs pooled"
    else:
        rate, h = t_interval([r["errors"]["rate"] for r in runs])
        low, high = max(0.0, rate - h), rate + h
        method = "Student t of the runs' rates, because the runs don't share one error rate"
    errors = {"rate": rate, "low": low, "high": high, "method": method, "homogeneity_p": p_same,
              "failures": sum(failures), "operations": sum(totals)}
    if high >= MAX_ERROR_RATE:
        reasons.append(f"the error rate's 95% interval reaches {MAX_ERROR_RATE:.0%}")

    lost = sum(r["lost"] for r in runs)
    # Lost messages the campaign traced to a known server defect, such as
    # Raven refusing mail for good (OpenGovMail/raven#356). They're reported,
    # not counted against the load.
    explained = sum(min(r["lost"], r.get("lost_explained", 0)) for r in runs)
    if lost > explained:
        reasons.append(f"{lost - explained} messages were lost")
    for r_i, r in enumerate(runs, 1):
        if r["late"]["share"] >= MAX_LATE_SHARE:
            reasons.append(f"run {r_i}: {r['late']['share']:.1%} of requests started late")
        noise = drift_noise(r["errors"]["operations"], (r.get("window") or {}).get("seconds", 0))
        if r["drift"] >= max(MAX_DRIFT, noise):
            reasons.append(f"run {r_i}: throughput drifted {r['drift']:.0%}")
        for key, trend in r["p95_trend"].items():
            second = r.get("p95_halves", {}).get(key, {}).get("second_ms")
            if trend >= MAX_P95_TREND and (second is None or second > TREND_TARGET_SHARE * SLOS[key]["target_ms"]):
                reasons.append(f"run {r_i}: {key} p95 rose {trend:.0%} across the window")

    not_checked = []
    for name in CAMPAIGN_CHECKS:
        if not all(name in r.get("checks", {}) for r in runs):
            not_checked.append(name)
            continue
        for r_i, r in enumerate(runs, 1):
            if not r["checks"][name]["ok"]:
                reasons.append(f"run {r_i}: {r['checks'][name]['detail']}")

    n = len(runs)
    if n < MIN_RUNS:
        stopping = "add a run"
    elif wide and n < MAX_RUNS:
        stopping = "add a run"
    elif wide:
        stopping = "high variance"
    else:
        stopping = "enough"
    return {
        "scenario": scenario, "load": load, "unit": unit, "runs": n,
        "metrics": metrics, "errors": errors, "lost": lost, "lost_explained": explained,
        "verdict": "fail" if reasons else "pass",
        "reasons": reasons,
        "stopping": stopping,
        "wide_intervals": wide,
        "not_checked": not_checked,
    }


# ---------------------------------------------------------------- report

def _seconds(ms):
    return f"{ms / 1000:.2f}"


def _ci(entry):
    p = entry["p95_ms"]
    if p["half_width"] is None:
        return f"{_seconds(p['mean'])} s"
    return f"{_seconds(p['mean'])} ± {_seconds(p['half_width'])} s"


def capacity(levels):
    """The highest load whose level passed with enough runs, per scenario."""
    best = {}
    for lv in levels:
        if lv["verdict"] == "pass" and lv["stopping"] in ("enough", "high variance"):
            if lv["scenario"] not in best or lv["load"] > best[lv["scenario"]]["load"]:
                best[lv["scenario"]] = lv
    return best


def table(levels):
    best = capacity(levels)
    lines = ["| Workload | Sustained load | p95 at that load (95% CI) |", "|---|---|---|"]
    for name, sc in SCENARIOS.items():
        lv = best.get(name)
        if not lv:
            continue
        parts = [f"{SLOS[k]['label']} {_ci(lv['metrics'][k])}" for k in sc["metrics"] if k in lv["metrics"]]
        note = " (high variance)" if lv["stopping"] == "high variance" else ""
        lines.append(f"| {sc['label']} | {lv['load']:,g} {lv['unit'] or sc['unit']} | {', '.join(parts)}{note} |")
    if best:
        errs = [lv["errors"] for lv in best.values()]
        worst = max(errs, key=lambda e: e["high"])
        lost = sum(lv["lost"] for lv in best.values())
        explained = sum(lv.get("lost_explained", 0) for lv in best.values())
        known = f", {explained} of them to a known server defect" if explained else ""
        lines.append(f"| Errors and loss | | {worst['rate']:.2%} (CI {worst['low']:.2%} to {worst['high']:.2%}), "
                     f"{lost} lost{known} |")
    return "\n".join(lines)


def charts(levels):
    """One Mermaid chart per scenario: p95 of its metrics against load, with the target as a flat line."""
    out = []
    by_scenario = defaultdict(list)
    for lv in levels:
        by_scenario[lv["scenario"]].append(lv)
    for name, sc in SCENARIOS.items():
        lvs = sorted(by_scenario.get(name, []), key=lambda lv: lv["load"])
        for key in sc["metrics"]:
            points = [(lv["load"], lv["metrics"][key]["p95_ms"]["mean"] / 1000) for lv in lvs if key in lv["metrics"]]
            if len(points) < 2:
                continue
            target = SLOS[key]["target_ms"] / 1000
            top = max(target, max(p for _, p in points)) * 1.2
            out.append("\n".join([
                "```mermaid",
                "xychart-beta",
                f'    title "{sc["label"]}: {SLOS[key]["label"].lower()} p95 against load, target {target:g} s"',
                f'    x-axis "{sc["unit"].capitalize()}" [{", ".join(f"{x:g}" for x, _ in points)}]',
                f'    y-axis "p95 (s)" 0 --> {math.ceil(top * 10) / 10:g}',
                f'    line [{", ".join(f"{p:.3f}" for _, p in points)}]',
                f'    line [{", ".join(f"{target:g}" for _ in points)}]',
                "```",
            ]))
    return "\n\n".join(out)


def update_markers(text, name, content):
    """Replace what's between <!-- capacity:NAME:start --> and <!-- capacity:NAME:end -->."""
    n = re.escape(name)
    pattern = re.compile(rf"(<!-- capacity:{n}:start -->).*?(<!-- capacity:{n}:end -->)", re.S)
    return pattern.subn(lambda m: f"{m.group(1)}\n{content}\n{m.group(2)}", text)


# ---------------------------------------------------------------- command line

def _load_json(paths):
    out = []
    for p in paths:
        with open(p, encoding="utf-8") as f:
            out.append(json.load(f))
    return out


def _write(obj, path):
    text = json.dumps(obj, indent=2, sort_keys=True) + "\n"
    if path:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        sys.stdout.write(text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("run", help="statistics for one run, from its raw logs")
    p.add_argument("raw", nargs="+", help="raw log files, or folders of them, from every Locust process of the run")
    p.add_argument("--skip", type=float, default=300.0,
                   help="seconds from the first request to leave out as ramp-up and warm-up (default 300)")
    p.add_argument("--duration", type=float, default=900.0, help="seconds in the steady window (default 900)")
    p.add_argument("--start", type=float, help="the window's start in Unix seconds, instead of --skip")
    p.add_argument("-o", "--output", help="write the JSON here instead of to standard output")

    p = sub.add_parser("level", help="combine the runs at one load")
    p.add_argument("runs", nargs="+", help="JSON files from analyze.py run")
    p.add_argument("--scenario", choices=sorted(SCENARIOS))
    p.add_argument("--load", type=float, help="the load, such as 6000")
    p.add_argument("--unit", help="the load's unit; defaults to the scenario's")
    p.add_argument("-o", "--output")

    p = sub.add_parser("report", help="capacity tables and charts from levels")
    p.add_argument("levels", nargs="+", help="JSON files from analyze.py level")
    p.add_argument("--profile", required=True, help="the server profile, such as 4cpu-16gb, used in marker names")
    p.add_argument("--update-docs", nargs="+", metavar="FILE",
                   help="write between <!-- capacity:PROFILE:start/end --> and "
                        "<!-- capacity:PROFILE-charts:start/end --> markers in these files")
    args = parser.parse_args(argv)

    try:
        if args.command == "run":
            paths = []
            for item in args.raw:
                paths += sorted(glob.glob(os.path.join(item, "*.csv"))) if os.path.isdir(item) else [item]
            _write(analyze_run(read_raw(paths), args.skip, args.duration, args.start), args.output)
        elif args.command == "level":
            unit = args.unit or (SCENARIOS[args.scenario]["unit"] if args.scenario else None)
            _write(analyze_level(_load_json(args.runs), args.scenario, args.load, unit), args.output)
        else:
            levels = _load_json(args.levels)
            missing = [lv for lv in levels if lv.get("scenario") is None or lv.get("load") is None]
            if missing:
                raise AnalysisError("Every level needs --scenario and --load for the report.")
            blocks = {args.profile: table(levels), f"{args.profile}-charts": charts(levels)}
            if not args.update_docs:
                print("\n\n".join(blocks.values()))
                return 0
            for path in args.update_docs:
                with open(path, encoding="utf-8") as f:
                    text = f.read()
                found = 0
                for name, content in blocks.items():
                    text, count = update_markers(text, name, content)
                    found += count
                if not found:
                    raise AnalysisError(f"{path} has no <!-- capacity:{args.profile}:start --> markers.")
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
                print(f"Updated {found} block(s) in {path}")
    except (AnalysisError, OSError, json.JSONDecodeError) as e:
        print(f"analyze.py: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
