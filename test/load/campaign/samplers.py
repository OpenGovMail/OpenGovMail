#!/usr/bin/env python3
# samplers.py - Record a machine's and its pods' resource use during a load test run
"""
Two samplers, each writing a CSV file until it's stopped:

  node   This machine's CPU (including steal), memory, disk and network, from
         /proc. Runs on the server and on the load generator.
  pods   Every pod's CPU use, CPU throttling and memory, from its cgroups, and
         every container's restart count, from kubectl. Runs on the server.

  python3 samplers.py node --out node.csv [--every 5]
  python3 samplers.py pods --out pods.csv --restarts restarts.csv [--every 5]

Counters are written as they are, cumulative; summary() in checks.py takes the
differences over the run's window. Only the Python standard library is used.
"""
import argparse
import csv
import json
import os
import re
import signal
import subprocess
import sys
import time

CPU_FIELDS = ("user", "nice", "system", "idle", "iowait", "irq", "softirq", "steal")
NODE_COLUMNS = ("time",) + tuple(f"cpu_{f}" for f in CPU_FIELDS) + (
    "mem_total", "mem_available", "disk_read_bytes", "disk_write_bytes", "net_rx_bytes", "net_tx_bytes")
POD_COLUMNS = ("time", "namespace", "pod", "container", "usage_usec", "nr_periods", "nr_throttled",
               "throttled_usec", "memory_bytes")
RESTART_COLUMNS = ("time", "namespace", "pod", "container", "restarts", "ready")

# Whole disks, not partitions, and network interfaces that aren't virtual, so
# traffic between pods isn't counted twice.
DISK = re.compile(r"^(sd[a-z]+|vd[a-z]+|xvd[a-z]+|nvme\d+n\d+)$")
VIRTUAL_NET = re.compile(r"^(lo|cni\d*|flannel.*|veth.*|docker\d*|br-.*|kube.*|cali.*|tunl.*|vxlan.*)$")
SECTOR = 512

POD_DIR = re.compile(r"pod([0-9a-f]{8}[-_][0-9a-f]{4}[-_][0-9a-f]{4}[-_][0-9a-f]{4}[-_][0-9a-f]{12})(\.slice)?$")
CONTAINER_ID = re.compile(r"([0-9a-f]{64})")


# ---------------------------------------------------------------- parsers

def parse_stat(text):
    """Cumulative jiffies of the all-CPU line of /proc/stat, by field."""
    for line in text.splitlines():
        if line.startswith("cpu "):
            values = [int(v) for v in line.split()[1:9]]
            values += [0] * (8 - len(values))
            return dict(zip(CPU_FIELDS, values))
    raise ValueError("/proc/stat has no cpu line")


def parse_meminfo(text):
    """(MemTotal, MemAvailable) in bytes."""
    kb = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        if key in ("MemTotal", "MemAvailable"):
            kb[key] = int(rest.split()[0]) * 1024
    return kb["MemTotal"], kb["MemAvailable"]


def parse_diskstats(text):
    """(bytes read, bytes written) since boot, summed over whole disks."""
    read = written = 0
    for line in text.splitlines():
        f = line.split()
        if len(f) >= 10 and DISK.match(f[2]):
            read += int(f[5]) * SECTOR
            written += int(f[9]) * SECTOR
    return read, written


def parse_net_dev(text):
    """(bytes received, bytes sent) since boot, summed over interfaces that aren't virtual."""
    rx = tx = 0
    for line in text.splitlines()[2:]:
        name, _, rest = line.partition(":")
        name = name.strip()
        if not rest or VIRTUAL_NET.match(name):
            continue
        f = rest.split()
        rx += int(f[0])
        tx += int(f[8])
    return rx, tx


def parse_cpu_stat(text):
    """The counters of a cgroup v2 cpu.stat file."""
    out = {}
    for line in text.splitlines():
        key, _, value = line.partition(" ")
        if value.strip().isdigit():
            out[key] = int(value)
    return out


def cpu_busy(a, b):
    """
    Shares (0 to 1) of CPU time between two parse_stat() readings: busy, which
    counts everything but idle and I/O wait, and steal on its own. Steal counts
    as busy, because the machine couldn't run then either.
    """
    delta = {k: b[k] - a[k] for k in CPU_FIELDS}
    total = sum(delta.values())
    if total <= 0:
        return 0.0, 0.0
    return (total - delta["idle"] - delta["iowait"]) / total, delta["steal"] / total


# ---------------------------------------------------------------- node

def _read(path):
    with open(path, encoding="ascii") as f:
        return f.read()


def node_row(proc="/proc"):
    stat = parse_stat(_read(f"{proc}/stat"))
    total, available = parse_meminfo(_read(f"{proc}/meminfo"))
    read, written = parse_diskstats(_read(f"{proc}/diskstats"))
    rx, tx = parse_net_dev(_read(f"{proc}/net/dev"))
    return [f"{time.time():.3f}"] + [stat[k] for k in CPU_FIELDS] + [total, available, read, written, rx, tx]


# ---------------------------------------------------------------- pods

def find_pod_cgroups(root="/sys/fs/cgroup"):
    """
    {pod UID: [(container ID or "", cgroup directory)]}. Works with the cgroupfs
    layout (kubepods/burstable/pod<uid>/<id>) and the systemd one
    (kubepods-burstable-pod<uid_>.slice/cri-containerd-<id>.scope).
    """
    found = {}
    for top in ("kubepods", "kubepods.slice"):
        base = os.path.join(root, top)
        for dirpath, dirnames, _ in os.walk(base):
            m = POD_DIR.search(os.path.basename(dirpath))
            if not m:
                continue
            uid = m.group(1).replace("_", "-")
            entries = [("", dirpath)]
            for d in dirnames:
                c = CONTAINER_ID.search(d)
                if c:
                    entries.append((c.group(1), os.path.join(dirpath, d)))
            found[uid] = entries
            dirnames[:] = []  # nothing below a pod's containers is needed
    return found


def pod_names(pods_json):
    """
    From `kubectl get pods -A -o json`: {uid: (namespace, pod)}, {container ID:
    container name}, and the restart rows.
    """
    names, containers, restarts = {}, {}, []
    for item in pods_json.get("items", []):
        meta = item["metadata"]
        names[meta["uid"]] = (meta["namespace"], meta["name"])
        for st in item.get("status", {}).get("containerStatuses", []) or []:
            cid = CONTAINER_ID.search(st.get("containerID") or "")
            if cid:
                containers[cid.group(1)] = st["name"]
            restarts.append((meta["namespace"], meta["name"], st["name"], st.get("restartCount", 0),
                             int(bool(st.get("ready")))))
    return names, containers, restarts


def pod_rows(cgroups, names, containers, now):
    rows = []
    for uid, entries in sorted(cgroups.items()):
        if uid not in names:
            continue
        ns, pod = names[uid]
        for cid, path in entries:
            try:
                stat = parse_cpu_stat(_read(os.path.join(path, "cpu.stat")))
            except OSError:
                continue
            try:
                memory = int(_read(os.path.join(path, "memory.current")).strip())
            except (OSError, ValueError):
                memory = ""
            container = containers.get(cid, cid[:12]) if cid else ""
            rows.append([f"{now:.3f}", ns, pod, container, stat.get("usage_usec", ""), stat.get("nr_periods", ""),
                         stat.get("nr_throttled", ""), stat.get("throttled_usec", ""), memory])
    return rows


def kubectl_pods():
    out = subprocess.run(["kubectl", "get", "pods", "-A", "-o", "json"], check=True, capture_output=True,
                         text=True, timeout=30).stdout
    return json.loads(out)


# ---------------------------------------------------------------- loops

class _Stop(Exception):
    pass


def _on_term(*_):
    raise _Stop()


def _writer(path, columns):
    f = open(path, "w", newline="", encoding="utf-8")  # noqa: SIM115 - closed by the caller
    w = csv.writer(f)
    w.writerow(columns)
    f.flush()
    return f, w


def run_node(out, every):
    f, w = _writer(out, NODE_COLUMNS)
    try:
        while True:
            w.writerow(node_row())
            f.flush()
            time.sleep(every)
    except (_Stop, KeyboardInterrupt):
        pass
    finally:
        f.close()


def run_pods(out, restarts_out, every, refresh=30.0):
    f, w = _writer(out, POD_COLUMNS)
    rf, rw = _writer(restarts_out, RESTART_COLUMNS)
    names, containers, last = {}, {}, 0.0
    try:
        while True:
            now = time.time()
            if now - last >= refresh:
                try:
                    names, containers, restarts = pod_names(kubectl_pods())
                    for row in restarts:
                        rw.writerow([f"{now:.3f}", *row])
                    rf.flush()
                    last = now
                except (subprocess.SubprocessError, OSError, ValueError) as e:
                    print(f"samplers.py: kubectl failed: {e}", file=sys.stderr)
            for row in pod_rows(find_pod_cgroups(), names, containers, now):
                w.writerow(row)
            f.flush()
            time.sleep(every)
    except (_Stop, KeyboardInterrupt):
        pass
    finally:
        f.close()
        rf.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("kind", choices=["node", "pods"])
    parser.add_argument("--out", required=True)
    parser.add_argument("--restarts", help="pods only: the CSV file for restart counts")
    parser.add_argument("--every", type=float, default=5.0, help="seconds between samples (default 5)")
    args = parser.parse_args(argv)
    signal.signal(signal.SIGTERM, _on_term)
    if args.kind == "node":
        run_node(args.out, args.every)
    else:
        if not args.restarts:
            parser.error("pods needs --restarts")
        run_pods(args.out, args.restarts, args.every)
    return 0


if __name__ == "__main__":
    sys.exit(main())
