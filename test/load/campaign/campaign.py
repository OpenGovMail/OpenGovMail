#!/usr/bin/env python3
# campaign.py - Run a whole capacity campaign from a matrix file
"""
Runs search.py's capacity search for each scenario in a matrix file, in
order, then builds the capacity table and charts with analyze.py report.

  python3 campaign.py matrix-phase1.toml --server root@12.34.56.78
  python3 campaign.py matrix-phase1.toml --server root@12.34.56.78 \\
      --update-docs ../../../README.md ../../../docs/reference/capacity.md

Runs already on disk are reused, so running it again continues where it
stopped. Results go to --out (results/campaign): a folder per scenario with a
folder per load and run, each scenario's search.json, and campaign.json with
every scenario's result.
"""
import argparse
import json
import sys
import time
import tomllib
from pathlib import Path

import run
import scenarios
import search

import analyze


def load_matrix(path):
    with open(path, "rb") as f:
        matrix = tomllib.load(f)
    if not matrix.get("profile"):
        raise run.CampaignError(f"{path} has no profile, such as profile = \"4cpu-16gb\".")
    entries = matrix.get("scenarios") or []
    if not entries:
        raise run.CampaignError(f"{path} has no [[scenarios]].")
    for e in entries:
        if e.get("name") not in scenarios.SCENARIOS:
            raise run.CampaignError(f"{path}: unknown scenario {e.get('name')!r}. "
                                    f"The scenarios are {', '.join(scenarios.SCENARIOS)}.")
        if not isinstance(e.get("start"), (int, float)) or e["start"] <= 0:
            raise run.CampaignError(f"{path}: scenario {e['name']} needs a positive start load.")
    return matrix


def chart_levels(out, scenario):
    """Every level of a scenario, one per load: the one with the most runs."""
    best = {}
    for path in sorted((Path(out) / scenario).glob("*/level.json")):
        lv = json.loads(path.read_text())
        if lv["load"] not in best or lv["runs"] > best[lv["load"]]["runs"]:
            best[lv["load"]] = lv
    return [best[k] for k in sorted(best)]


def write_levels(out, names):
    """Write the levels the report uses to out/levels and return their paths."""
    folder = Path(out) / "levels"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.json"):
        old.unlink()
    paths = []
    for name in names:
        for lv in chart_levels(out, name):
            path = folder / f"{name}-{run.fmt_load(lv['load'])}.json"
            path.write_text(json.dumps(lv, indent=2, sort_keys=True) + "\n")
            paths.append(str(path))
    return paths


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("matrix", type=Path, help="the matrix file, such as matrix-phase1.toml")
    parser.add_argument("--only", nargs="+", choices=scenarios.SCENARIOS, help="run only these scenarios")
    parser.add_argument("--update-docs", nargs="+", metavar="FILE",
                        help="write the table and charts between the profile's markers in these files")
    run.add_common(parser)
    cfg = parser.parse_args(argv)
    run.check_common(parser, cfg)
    try:
        matrix = load_matrix(cfg.matrix)
    except (run.CampaignError, OSError, tomllib.TOMLDecodeError) as e:
        print(f"campaign.py: {e}", file=sys.stderr)
        return 1
    entries = [e for e in matrix["scenarios"] if not cfg.only or e["name"] in cfg.only]
    runner = run.Runner(cfg, run.dry_run_execute if cfg.dry_run else run.execute)

    summary = {"matrix": str(cfg.matrix), "profile": matrix["profile"], "description": matrix.get("description"),
               "started": time.time(), "scenarios": {}}
    failed = False
    for entry in entries:
        run.log(f"Searching for the capacity of {entry['name']}, from {entry['start']:g}")
        try:
            result = search.search(runner, entry["name"], entry["start"])
        except run.CampaignError as e:
            if cfg.dry_run:
                continue
            run.log(f"{entry['name']}: {e}")
            summary["scenarios"][entry["name"]] = {"error": str(e)}
            failed = True
            continue
        search.write_result(runner, result)
        summary["scenarios"][entry["name"]] = {k: result[k] for k in ("capacity", "steps", "bisections",
                                                                        "confirmations")}
    if cfg.dry_run:
        return 0
    summary["ended"] = time.time()
    cfg.out.mkdir(parents=True, exist_ok=True)
    (cfg.out / "campaign.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")

    levels = write_levels(cfg.out, [e["name"] for e in entries])
    if levels:
        report = ["report", *levels, "--profile", matrix["profile"]]
        if cfg.update_docs:
            report += ["--update-docs", *cfg.update_docs]
        if analyze.main(report) != 0:
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
