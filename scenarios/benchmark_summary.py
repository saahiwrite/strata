#!/usr/bin/env python3
"""benchmark_summary.py: average several benchmark runs (#46).

Each run of scenarios/benchmark.py writes one CSV (one row per incident). This
script reads several of them and prints, per scenario, how often it ended
RESOLVED and the mean, min and max detect and close times, then the overall
measures with their spread across runs.

Usage (from the repo root):
    python3 scenarios/benchmark_summary.py docs/benchmark/repeats/run*.csv

Detect is the first incident's detect time. Close is when the last of the
scenario's incidents closed (the latest close time). benchmark.py's per-run table
shows the close time of the last row instead, which is smaller when an earlier
incident closed later (S10 on 2026-11-26: 60s there, 146s here).
"""
import csv
import statistics
import sys

EXPECT_NO_INCIDENT = {"S07"}


def load(path):
    by_scenario = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            by_scenario.setdefault(row["scenario"], []).append(row)
    return by_scenario


def close_time(rows):
    """When the scenario's last incident closed, or None if nothing opened."""
    closes = [float(r["close_s"]) for r in rows if r["close_s"]]
    return max(closes) if closes else None


def spread(values, unit="s"):
    """'48s (40-55)' for several values, '48s' for one, '-' for none."""
    if not values:
        return "-"
    mean = f"{statistics.mean(values):.0f}{unit}"
    if len(values) == 1 or min(values) == max(values):
        return mean
    return f"{mean} ({min(values):.0f}-{max(values):.0f})"


def run_measures(by_scenario):
    """The overall measures for one run, as in benchmark.py's summary."""
    faulty = [s for s in by_scenario if s not in EXPECT_NO_INCIDENT]
    auto = [s for s in faulty
            if by_scenario[s][0]["status"] != "NO_INCIDENT"
            and by_scenario[s][-1]["status"] == "RESOLVED"]
    rows = [r for s in by_scenario for r in by_scenario[s]]
    detects = [float(r["detect_s"]) for r in rows if r["detect_s"]]
    mttr = [close_time(by_scenario[s]) for s in auto]
    noise = [s for s in by_scenario
             if s in EXPECT_NO_INCIDENT and by_scenario[s][0]["status"] != "NO_INCIDENT"]
    false_fixes = [r for r in rows if r["decision"] == "FAILED"]
    return {
        "auto": len(auto),
        "faulty": len(faulty),
        "mttr": statistics.mean(mttr) if mttr else None,
        "mttd": statistics.mean(detects) if detects else None,
        "false_alarms": len(noise),
        "false_fixes": len(false_fixes),
        "incidents": len([r for r in rows if r["status"] != "NO_INCIDENT"]),
    }


def main(paths):
    if not paths:
        sys.exit(__doc__)
    runs = [load(p) for p in paths]
    scenarios = sorted({s for run in runs for s in run})

    print(f"{len(runs)} runs: {', '.join(paths)}\n")
    print("| Scenario | Final status per run | Resolved | Detect, mean (min-max) | Close, mean (min-max) |")
    print("|---|---|---|---|---|")
    for sid in scenarios:
        results = [run[sid] for run in runs if sid in run]
        finals = [r[-1]["status"] for r in results]
        detects = [float(r[0]["detect_s"]) for r in results if r[0]["detect_s"]]
        closes = [c for c in map(close_time, results) if c is not None]
        resolved = sum(f == "RESOLVED" for f in finals)
        print(f"| {sid} | {', '.join(finals)} | {resolved}/{len(finals)} | "
              f"{spread(detects)} | {spread(closes)} |")

    measures = [run_measures(run) for run in runs]
    def values(key):
        return [m[key] for m in measures if m[key] is not None]

    print("\n| Measure | Mean over runs (min-max) | Per run |")
    print("|---|---|---|")
    rates = [m["auto"] / m["faulty"] * 100 for m in measures if m["faulty"]]
    per_run = ", ".join(f"{m['auto']}/{m['faulty']}" for m in measures)
    print(f"| Auto-resolution rate | {spread(rates, '%')} | {per_run} |")
    for key, label in [("mttr", "MTTR, injection to RESOLVED"), ("mttd", "Mean time to detect")]:
        print(f"| {label} | {spread(values(key))} | "
              f"{', '.join(f'{v:.0f}s' for v in values(key))} |")
    for key, label in [("false_alarms", "False alarms (S07)"),
                       ("false_fixes", "False fixes (verifier said not recovered)"),
                       ("incidents", "Incidents")]:
        print(f"| {label} | {spread(values(key), '')} | "
              f"{', '.join(str(v) for v in values(key))} |")


if __name__ == "__main__":
    main(sys.argv[1:])
