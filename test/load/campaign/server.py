#!/usr/bin/env python3
# server.py - The campaign's commands on the server under test
"""
Run as root on the server, from this folder. run.py calls it over SSH.

  info                    versions and hardware, as JSON
  snapshot                stop the installation, copy every volume, start it again
  reset                   stop the installation, put the snapshot back, start it again
  samplers start DIR      start the node, pod and Postfix queue samplers, writing to DIR
  samplers stop DIR       stop them
  events SINCE            image pulls since a Unix time, as JSON
  bounces SINCE           messages Raven refused for good since a Unix time, as JSON

A snapshot is taken once, after the test users are created and their
mailboxes seeded. Each run then starts from a reset: the same data, an empty
Postfix queue, new pods and an empty page cache.

Volumes are copied as files, so this needs k3s's local-path storage, where
every volume is a folder on the node. Only the Python standard library is used.
"""
import argparse
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE = Path(os.environ.get("LOAD_TEST_STATE_DIR") or "/var/lib/opengovmail-loadtest")
SNAPSHOT = STATE / "snapshot"
REPLICAS = STATE / "replicas.json"
STOP_TIMEOUT = 300
START_TIMEOUT = 900

# k3s's kubectl finds its config by itself, but helm doesn't.
if "KUBECONFIG" not in os.environ and os.path.exists("/etc/rancher/k3s/k3s.yaml"):
    os.environ["KUBECONFIG"] = "/etc/rancher/k3s/k3s.yaml"


class ServerError(Exception):
    pass


def sh(args, timeout=120, check=True):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise ServerError(f"{args[0]} isn't installed") from None
    except subprocess.TimeoutExpired:
        raise ServerError(f"{' '.join(args)} didn't finish in {timeout} s") from None
    if check and p.returncode != 0:
        raise ServerError(f"{' '.join(args)} failed: {p.stderr.strip() or p.stdout.strip()}")
    return p.stdout


def kubectl_json(*args):
    return json.loads(sh(["kubectl", *args, "-o", "json"]))


def log(*args):
    print(*args, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- info

def cpu_model(cpuinfo):
    for line in cpuinfo.splitlines():
        if line.startswith("model name"):
            return line.partition(":")[2].strip()
    return platform.processor() or "unknown"


def hardware():
    with open("/proc/cpuinfo", encoding="utf-8") as f:
        model = cpu_model(f.read())
    with open("/proc/meminfo", encoding="ascii") as f:
        mem_kb = int(f.readline().split()[1])
    return {"cpus": os.cpu_count(), "cpu_model": model, "memory_bytes": mem_kb * 1024,
            "kernel": platform.release(), "machine": platform.machine()}


def info(namespace):
    out = {"hardware": hardware()}
    try:
        version = kubectl_json("version")
        out["kubernetes"] = version.get("serverVersion", {}).get("gitVersion")
    except (ServerError, ValueError) as e:
        out["kubernetes"] = f"unknown: {e}"
    try:
        releases = json.loads(sh(["helm", "list", "-n", namespace, "-o", "json"]))
        out["helm_releases"] = [{k: r.get(k) for k in ("name", "chart", "app_version", "revision")}
                                for r in releases]
    except (ServerError, ValueError) as e:
        out["helm_releases"] = f"unknown: {e}"
    images = {}
    for item in kubectl_json("get", "pods", "-n", namespace).get("items", []):
        for st in item.get("status", {}).get("containerStatuses", []) or []:
            images[st["image"]] = st.get("imageID", "")
    out["images"] = dict(sorted(images.items()))
    try:
        out["checkout"] = sh(["git", "-C", str(HERE), "rev-parse", "HEAD"]).strip()
        out["checkout_dirty"] = bool(sh(["git", "-C", str(HERE), "status", "--porcelain", "--untracked-files=no"]).strip())
    except ServerError:
        out["checkout"] = "unknown"
    return out


# ---------------------------------------------------------------- stop and start

def workloads(namespace):
    out = []
    for kind in ("deployment", "statefulset"):
        for item in kubectl_json("get", kind, "-n", namespace).get("items", []):
            out.append({"kind": kind, "name": item["metadata"]["name"],
                        "replicas": item.get("spec", {}).get("replicas", 1)})
    return out


def running_pods(namespace):
    return sh(["kubectl", "get", "pods", "-n", namespace, "-o", "name",
               "--field-selector", "status.phase!=Succeeded,status.phase!=Failed"]).split()


def stop(namespace):
    """Scale every Deployment and StatefulSet to 0 and wait until their pods are gone."""
    if REPLICAS.exists():
        # A stop that didn't start again. Its file has the real replica counts.
        saved = json.loads(REPLICAS.read_text())
    else:
        saved = workloads(namespace)
        STATE.mkdir(parents=True, exist_ok=True)
        REPLICAS.write_text(json.dumps(saved, indent=2))
    for w in saved:
        sh(["kubectl", "scale", w["kind"], w["name"], "-n", namespace, "--replicas=0"])
    deadline = time.time() + STOP_TIMEOUT
    while running_pods(namespace):
        if time.time() > deadline:
            raise ServerError(f"These pods didn't stop in {STOP_TIMEOUT} s: {' '.join(running_pods(namespace))}")
        time.sleep(3)


def start(namespace):
    """Scale the workloads back to what stop() saved and wait until they're ready."""
    if not REPLICAS.exists():
        raise ServerError(f"{REPLICAS} doesn't exist, so there's nothing to start.")
    saved = json.loads(REPLICAS.read_text())
    for w in saved:
        sh(["kubectl", "scale", w["kind"], w["name"], "-n", namespace, f"--replicas={w['replicas']}"])
    for w in saved:
        if w["replicas"]:
            sh(["kubectl", "rollout", "status", f"{w['kind']}/{w['name']}", "-n", namespace,
                f"--timeout={START_TIMEOUT}s"], timeout=START_TIMEOUT + 30)
    REPLICAS.unlink()


# ---------------------------------------------------------------- volumes

def volumes(namespace):
    """{PVC name: folder on this node} for every bound PVC in the namespace."""
    out = {}
    for pvc in kubectl_json("get", "pvc", "-n", namespace).get("items", []):
        pv_name = pvc.get("spec", {}).get("volumeName")
        if not pv_name:
            continue
        spec = kubectl_json("get", "pv", pv_name).get("spec", {})
        path = (spec.get("local") or {}).get("path") or (spec.get("hostPath") or {}).get("path")
        if not path:
            raise ServerError(f"PVC {pvc['metadata']['name']} isn't a local-path volume, so it can't be copied as a folder.")
        out[pvc["metadata"]["name"]] = path
    if not out:
        raise ServerError(f"Namespace {namespace} has no volumes. Is the chart installed there?")
    return out


def copy_tree(src, dst):
    """Make dst an exact copy of src, owners and permissions included."""
    Path(dst).mkdir(parents=True, exist_ok=True)
    sh(["rsync", "-aHAX", "--numeric-ids", "--delete", f"{src}/", f"{dst}/"], timeout=3600)


def drop_caches():
    sh(["sync"], timeout=600)
    with open("/proc/sys/vm/drop_caches", "w", encoding="ascii") as f:
        f.write("3\n")


def snapshot(namespace):
    vols = volumes(namespace)
    log(f"Stopping namespace {namespace}")
    stop(namespace)
    try:
        if SNAPSHOT.exists():
            shutil.rmtree(SNAPSHOT)
        sizes = {}
        for pvc, path in vols.items():
            log(f"Copying {pvc} from {path}")
            copy_tree(path, SNAPSHOT / "volumes" / pvc)
            sizes[pvc] = int(sh(["du", "-sb", path]).split()[0])
        (SNAPSHOT / "manifest.json").write_text(json.dumps(
            {"namespace": namespace, "taken": time.time(), "volumes": vols, "bytes": sizes}, indent=2))
    finally:
        log("Starting it again")
        start(namespace)
    return {"volumes": sorted(vols), "bytes": sizes}


def reset(namespace):
    manifest_path = SNAPSHOT / "manifest.json"
    if not manifest_path.exists():
        raise ServerError(f"There's no snapshot in {SNAPSHOT}. Take one with server.py snapshot after seeding.")
    manifest = json.loads(manifest_path.read_text())
    if manifest["namespace"] != namespace:
        raise ServerError(f"The snapshot is of namespace {manifest['namespace']}, not {namespace}.")
    vols = volumes(namespace)
    if set(vols) != set(manifest["volumes"]):
        raise ServerError(f"The volumes changed since the snapshot: {sorted(vols)} now, "
                          f"{sorted(manifest['volumes'])} then. Take a new snapshot.")
    started = time.time()
    stop(namespace)
    for pvc, path in vols.items():
        copy_tree(SNAPSHOT / "volumes" / pvc, path)
    drop_caches()
    start(namespace)
    return {"seconds": time.time() - started, "snapshot_taken": manifest["taken"]}


# ---------------------------------------------------------------- samplers

def samplers_start(namespace, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    py = sys.executable
    commands = {
        "node": [py, str(HERE / "samplers.py"), "node", "--out", str(out / "node.csv")],
        "pods": [py, str(HERE / "samplers.py"), "pods", "--out", str(out / "pods.csv"),
                 "--restarts", str(out / "restarts.csv")],
        "queue": ["sh", str(HERE.parent / "postfix_queue.sh"), namespace, "5"],
    }
    pids = {}
    for name, cmd in commands.items():
        stdout = open(out / "postfix-queue.csv", "w", encoding="utf-8") if name == "queue" else subprocess.DEVNULL  # noqa: SIM115
        stderr = open(out / f"{name}.err", "w", encoding="utf-8")  # noqa: SIM115
        p = subprocess.Popen(cmd, stdout=stdout, stderr=stderr, start_new_session=True)
        pids[name] = p.pid
    (out / "pids.json").write_text(json.dumps(pids))
    return pids


def samplers_stop(out_dir):
    pids_file = Path(out_dir) / "pids.json"
    if not pids_file.exists():
        raise ServerError(f"No samplers were started in {out_dir}")
    for name, pid in json.loads(pids_file.read_text()).items():
        try:
            os.killpg(pid, signal.SIGTERM)  # the queue sampler's kubectl too
        except ProcessLookupError:
            log(f"The {name} sampler had already stopped. See {name}.err.")
    pids_file.unlink()
    return {"stopped": True}


# ---------------------------------------------------------------- events

def _event_time(e):
    from datetime import datetime
    stamp = e.get("lastTimestamp") or e.get("eventTime") or e.get("firstTimestamp")
    if not stamp:
        return None
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def image_pulls(events_json, since):
    """Image pulls (reason Pulling) that happened at or after since, a Unix time."""
    out = []
    for e in events_json.get("items", []):
        t = _event_time(e)
        if e.get("reason") == "Pulling" and t is not None and t >= since:
            obj = e.get("involvedObject", {})
            out.append({"time": t, "namespace": obj.get("namespace"), "pod": obj.get("name"),
                        "message": e.get("message", "")})
    return out


# ---------------------------------------------------------------- Raven bounces

# Errors from Raven's own defects that it answers with a permanent 5xx, so
# Postfix bounces mail that a retry would deliver (OpenGovMail/raven#356, #357).
RAVEN_DEFECTS = ("UNIQUE constraint failed", "database is locked", "mailbox already exists")
_BOUNCE = re.compile(r"^(\w{3} +\d+ \d\d:\d\d:\d\d) \S+ postfix/lmtp\[\d+\]: \w+: to=<([^>]*)>, "
                     r"relay=[^,]*raven[^,]*,.* status=bounced \((.*)\)$")


def raven_bounces(log_text, since, year):
    """
    Messages Raven refused with a permanent error at or after since, from
    Postfix's mail log. Postfix leaves the year out, so year fills it in. Its
    times are UTC, as in the container. defect is the matching RAVEN_DEFECTS
    entry, or None for any other refusal.
    """
    from datetime import datetime, timezone
    out = []
    for line in log_text.splitlines():
        m = _BOUNCE.match(line)
        if not m:
            continue
        stamp = " ".join(m.group(1).split())
        t = datetime.strptime(f"{year} {stamp}", "%Y %b %d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
        if t < since:
            continue
        reply = m.group(3)
        out.append({"time": t, "recipient": m.group(2), "reply": reply,
                    "defect": next((d for d in RAVEN_DEFECTS if d in reply), None)})
    return out


def bounces(namespace, since):
    from datetime import datetime, timezone
    pod = sh(["kubectl", "-n", namespace, "get", "pod", "-l", "app.kubernetes.io/name=postfix",
              "--field-selector=status.phase=Running", "-o", "jsonpath={.items[0].metadata.name}"]).strip()
    if not pod:
        raise ServerError(f"No running Postfix pod in namespace {namespace}")
    text = sh(["kubectl", "-n", namespace, "exec", pod, "-c", "postfix", "--", "sh", "-c",
               'grep -F "status=bounced" "$(postconf -h maillog_file)" || true'], timeout=300)
    return raven_bounces(text, since, datetime.fromtimestamp(since, timezone.utc).year)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("-n", "--namespace", default="opengovmail")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("info")
    sub.add_parser("snapshot")
    sub.add_parser("reset")
    p = sub.add_parser("samplers")
    p.add_argument("action", choices=["start", "stop"])
    p.add_argument("dir")
    p = sub.add_parser("events")
    p.add_argument("since", type=float)
    p = sub.add_parser("bounces")
    p.add_argument("since", type=float)
    args = parser.parse_args(argv)

    if os.geteuid() != 0 and args.command in ("snapshot", "reset"):
        print("server.py: snapshot and reset need root, to copy the volumes.", file=sys.stderr)
        return 1
    try:
        if args.command == "info":
            result = info(args.namespace)
        elif args.command == "snapshot":
            result = snapshot(args.namespace)
        elif args.command == "reset":
            result = reset(args.namespace)
        elif args.command == "samplers":
            result = (samplers_start(args.namespace, args.dir) if args.action == "start"
                      else samplers_stop(args.dir))
        elif args.command == "bounces":
            result = bounces(args.namespace, args.since)
        else:
            result = image_pulls(kubectl_json("get", "events", "-A"), args.since)
    except (ServerError, OSError, ValueError) as e:
        print(f"server.py: {e}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
