# checks.py - Judge a run from its samples: is it valid, and did the server keep up?
"""
Two kinds of check, both over the run's steady window:

- Validity. A run where the load generator or the host was the bottleneck
  measures them, not OpenGovMail, so it's thrown out and run again: the load
  generator's CPU over 70%, steal on the server over 15%, a round trip over
  5 ms, the clocks more than 10 ms apart, or an image pulled during the run.
- Pass conditions the raw logs can't show: the offered load was delivered
  (scenarios.offered_check), the Postfix queue didn't grow, and no pod
  restarted. A failure here fails the load; the run itself is valid.
"""
import csv
import math
import os
import statistics

from samplers import CPU_FIELDS, cpu_busy

MAX_LOADGEN_CPU = 0.70
MAX_STEAL = 0.15   # a run is thrown out above this
NOTE_STEAL = 0.05  # a run is kept but noted above this: other tenants took some CPU
MAX_RTT_MS = 5.0
MAX_CLOCK_OFFSET_MS = 10.0
MAX_QUEUE_GROWTH = 10    # messages more in the queue at the end of the window than at its start, by trend
MIN_SAMPLES = 3
TEXT_COLUMNS = {"namespace", "pod", "container"}   # a container ID such as 182603e27500 parses as a number


def read_csv(path):
    """Rows of a sampler's CSV file, with numbers as floats except in TEXT_COLUMNS; [] if it doesn't exist."""
    if not os.path.exists(path):
        return []
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            out = {}
            for k, v in row.items():
                if k in TEXT_COLUMNS:
                    out[k] = v
                    continue
                try:
                    out[k] = float(v)
                except (TypeError, ValueError):
                    out[k] = v
            rows.append(out)
    return rows


def _in_window(rows, start, end):
    return [r for r in rows if isinstance(r.get("time"), float) and start <= r["time"] <= end]


def node_summary(rows, start, end):
    """CPU busy and steal shares, memory and I/O rates over the window, or None without enough samples."""
    rows = _in_window(rows, start, end)
    if len(rows) < MIN_SAMPLES:
        return None
    a, b = rows[0], rows[-1]
    seconds = b["time"] - a["time"]
    busy, steal = cpu_busy({k: a[f"cpu_{k}"] for k in CPU_FIELDS}, {k: b[f"cpu_{k}"] for k in CPU_FIELDS})
    used = [r["mem_total"] - r["mem_available"] for r in rows]
    rate = lambda key: (b[key] - a[key]) / seconds if seconds > 0 else 0.0  # noqa: E731
    return {
        "samples": len(rows), "seconds": seconds,
        "cpu_busy": busy, "cpu_steal": steal,
        "memory_used_bytes": {"mean": statistics.fmean(used), "max": max(used)},
        "memory_total_bytes": b["mem_total"],
        "disk_read_bytes_per_second": rate("disk_read_bytes"),
        "disk_write_bytes_per_second": rate("disk_write_bytes"),
        "net_rx_bytes_per_second": rate("net_rx_bytes"),
        "net_tx_bytes_per_second": rate("net_tx_bytes"),
    }


def pod_summary(rows, start, end):
    """Per pod and container: CPU cores used, the share of CPU periods throttled, and peak memory."""
    groups = {}
    for r in _in_window(rows, start, end):
        groups.setdefault((r["namespace"], r["pod"], r["container"] or ""), []).append(r)
    out = []
    for (ns, pod, container), rs in sorted(groups.items()):
        if len(rs) < 2:
            continue
        a, b = rs[0], rs[-1]
        seconds = b["time"] - a["time"]

        def delta(key, a=a, b=b):
            return b[key] - a[key] if isinstance(a.get(key), float) and isinstance(b.get(key), float) else None

        usage, periods, throttled = delta("usage_usec"), delta("nr_periods"), delta("nr_throttled")
        memory = [r["memory_bytes"] for r in rs if isinstance(r.get("memory_bytes"), float)]
        out.append({
            "namespace": ns, "pod": pod, "container": container,
            "cpu_cores": usage / 1e6 / seconds if usage is not None and seconds > 0 else None,
            "throttled_share": throttled / periods if periods else 0.0,
            "throttled_seconds": (delta("throttled_usec") or 0.0) / 1e6,
            "memory_max_bytes": max(memory) if memory else None,
        })
    out.sort(key=lambda p: -(p["cpu_cores"] or 0))
    return out


def restarts_check(rows):
    """
    Compare the first and last restart samples of the run. A restart, or a pod
    that appeared or disappeared, fails the load: the run is valid, and shows
    the server can't take that load.
    """
    times = sorted({r["time"] for r in rows if isinstance(r.get("time"), float)})
    if len(times) < 2:
        return None
    first = {(r["namespace"], r["pod"], r["container"]): r["restarts"] for r in rows if r["time"] == times[0]}
    last = {(r["namespace"], r["pod"], r["container"]): r["restarts"] for r in rows if r["time"] == times[-1]}
    problems = []
    for key in sorted(set(first) | set(last)):
        name = "/".join(key)
        if key not in first:
            problems.append(f"{name} started during the run")
        elif key not in last:
            problems.append(f"{name} stopped during the run")
        elif last[key] > first[key]:
            problems.append(f"{name} restarted {int(last[key] - first[key])} times")
    if problems:
        return {"ok": False, "detail": "pods changed during the run: " + "; ".join(problems)}
    return {"ok": True, "detail": f"no pod restarted, of {len(last)} containers"}


def queue_check(rows, start, end):
    """Whether the Postfix queue (incoming, active and deferred) grew across the window, by its trend."""
    points = []
    for r in _in_window(rows, start, end):
        values = [r.get(k) for k in ("incoming", "active", "deferred")]
        if all(isinstance(v, float) for v in values):
            points.append((r["time"], sum(values)))
    if len(points) < MIN_SAMPLES:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    per_second = sum((x - mx) * (y - my) for x, y in points) / sxx if sxx else 0.0
    growth = per_second * (end - start)
    detail = (f"the Postfix queue's trend is {growth:+.0f} messages across the window, "
              f"peak {max(ys):.0f}, last {ys[-1]:.0f}")
    return {"ok": growth <= MAX_QUEUE_GROWTH, "detail": detail, "growth": growth, "peak": max(ys)}


def validity(loadgen, server, pulls, rtt_ms, clock_offset_ms):
    """(valid, reasons): whether the run measured OpenGovMail rather than the load generator or the host."""
    reasons = []
    if loadgen is None:
        reasons.append("the load generator's CPU wasn't sampled")
    elif loadgen["cpu_busy"] > MAX_LOADGEN_CPU:
        reasons.append(f"the load generator's CPU averaged {loadgen['cpu_busy']:.0%}, over {MAX_LOADGEN_CPU:.0%}")
    if server is None:
        reasons.append("the server's CPU wasn't sampled")
    elif server["cpu_steal"] > MAX_STEAL:
        reasons.append(f"CPU steal on the server averaged {server['cpu_steal']:.1%}, over {MAX_STEAL:.0%}")
    if rtt_ms is None or not math.isfinite(rtt_ms):
        reasons.append("the round trip to the server couldn't be measured")
    elif rtt_ms > MAX_RTT_MS:
        reasons.append(f"the round trip to the server was {rtt_ms:.1f} ms, over {MAX_RTT_MS:g} ms")
    if clock_offset_ms is not None and clock_offset_ms > MAX_CLOCK_OFFSET_MS:
        reasons.append(f"the clocks may be {clock_offset_ms:.1f} ms apart, over {MAX_CLOCK_OFFSET_MS:g} ms")
    if pulls:
        reasons.append(f"{len(pulls)} images were pulled during the run")
    return not reasons, reasons


def steal_notes(server):
    """Notes for a valid run that the reader should know about: CPU steal over NOTE_STEAL."""
    if server and server["cpu_steal"] > NOTE_STEAL:
        return [f"CPU steal on the server averaged {server['cpu_steal']:.1%}: other tenants took some of "
                "its CPU, so the capacity may read low"]
    return []


def chrony_offset_ms(tracking):
    """The clock's offset from NTP in ms, from `chronyc tracking`, or None."""
    for line in tracking.splitlines():
        if line.strip().startswith("System time"):
            try:
                return abs(float(line.split(":", 1)[1].split()[0])) * 1000
            except (IndexError, ValueError):
                return None
    return None
