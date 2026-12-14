#!/usr/bin/env python3
# search.py - Find one scenario's capacity: step up, bisect, then confirm
"""
The capacity search for one scenario:

1. Steps: one run with a 5 minute window at each load, starting at --start and
   1.5 times higher each step, until a step fails.
2. Bisection: two runs with a 10 minute window between the last load that
   passed and the first that failed, at their geometric mean. That narrows
   the capacity down to about 10%.
3. Confirmation: 5 to 10 runs with a 15 minute window at the highest load that
   passed, until the stopping rule is met. If the load fails, the search steps
   down 10% and confirms again. A failed confirmation stays in the results.

  python3 search.py --server root@12.34.56.78 --scenario mail-flow --start 3000

Runs already on disk are reused, so running it again continues where it
stopped. It prints the confirmed level as JSON and writes it to search.json in
the scenario's results folder.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import run
import scenarios

FACTOR = 1.5
MAX_STEPS = 12
BISECTIONS = 2
STEP_DOWN = 0.9
MAX_STEP_DOWNS = 5


def round_load(load):
    """Round to 3 significant figures, so loads read well in the report."""
    if load <= 0:
        return load
    digits = 3 - int(math.floor(math.log10(load))) - 1
    value = round(load, digits)
    return int(value) if value == int(value) else value


def next_load(scenario, load):
    """round_load(), and a whole number of mail apps for imap-sessions."""
    load = round_load(load)
    return max(1, round(load)) if scenario == "imap-sessions" else load


def search(runner, scenario, start, factor=FACTOR, max_steps=MAX_STEPS):
    """Return {"capacity", "level", "steps", "bisections", "confirmations"} for scenario."""
    steps, bisections, confirmations = [], [], []
    last_pass = first_fail = None
    load = next_load(scenario, start)
    for _ in range(max_steps):
        lv = runner.level(scenario, "step", load, 1)
        steps.append({"load": load, "verdict": lv["verdict"], "reasons": lv["reasons"]})
        if lv["verdict"] == "fail":
            first_fail = load
            break
        last_pass = load
        load = next_load(scenario, load * factor)
    if last_pass is None:
        raise run.CampaignError(f"{scenario} failed its first step, at {start:g}. Start lower: {steps[0]['reasons']}")
    if first_fail is None:
        raise run.CampaignError(f"{scenario} passed {max_steps} steps, up to {last_pass:g}. Start higher.")

    low, high = last_pass, first_fail
    for _ in range(BISECTIONS):
        mid = next_load(scenario, math.sqrt(low * high))
        if mid in (low, high):
            break
        lv = runner.level(scenario, "bisect", mid, 1)
        bisections.append({"load": mid, "verdict": lv["verdict"], "reasons": lv["reasons"]})
        if lv["verdict"] == "pass":
            low = mid
        else:
            high = mid

    candidate = low
    for _ in range(MAX_STEP_DOWNS + 1):
        lv = runner.confirm(scenario, candidate)
        confirmations.append({"load": candidate, "verdict": lv["verdict"], "runs": lv["runs"],
                              "stopping": lv["stopping"], "reasons": lv["reasons"]})
        if lv["verdict"] == "pass":
            return {"scenario": scenario, "capacity": candidate, "level": lv, "steps": steps,
                    "bisections": bisections, "confirmations": confirmations}
        candidate = next_load(scenario, candidate * STEP_DOWN)
    raise run.CampaignError(f"{scenario} failed {MAX_STEP_DOWNS + 1} confirmations, down to "
                            f"{confirmations[-1]['load']:g}: {confirmations[-1]['reasons']}")


def write_result(runner, result):
    path = Path(runner.cfg.out) / result["scenario"] / "search.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--scenario", required=True, choices=scenarios.SCENARIOS)
    parser.add_argument("--start", type=float, required=True, help="the first step's load, in the scenario's unit")
    run.add_common(parser)
    cfg = parser.parse_args(argv)
    run.check_common(parser, cfg)
    runner = run.Runner(cfg, run.dry_run_execute if cfg.dry_run else run.execute)
    try:
        result = search(runner, cfg.scenario, cfg.start)
    except run.CampaignError as e:
        if cfg.dry_run:
            return 0
        print(f"search.py: {e}", file=sys.stderr)
        return 1
    path = write_result(runner, result)
    print(json.dumps({k: result[k] for k in ("scenario", "capacity", "steps", "bisections", "confirmations")}, indent=2))
    print(f"Wrote {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
