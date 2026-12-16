#!/usr/bin/env python3
"""Detection time per alert, from the benchmark CSVs (#46).

detect_s is the time from injection to the healer opening an incident, so it
measures the monitoring side only: scrape, the alert rule's `for:`, and the
Alertmanager group_wait. The healer mode should not change it. This prints,
per alert, the first incident of each scenario across all mode files given.

Later incidents in the same scenario are left out (for example S04's second
crash or S11's ServiceDown after the memory alert), because their detect_s is
still counted from the first injection, not from their own fault.

S13 (traffic spike) builds up slowly, so its alert comes minutes after the
injection. Pass --exclude S13 to leave it out.

Usage: python3 scenarios/detect_summary.py [--exclude S13] docs/benchmark/modes/*.csv
"""
import csv
import statistics
import sys
from collections import defaultdict


def first_incidents(paths, exclude=()):
    rows = []
    for path in paths:
        seen = set()
        with open(path, newline="") as f:
            for row in csv.DictReader(f):
                key = (row["mode"], row["scenario"])
                if not row["detect_s"] or key in seen or row["scenario"] in exclude:
                    continue
                seen.add(key)
                rows.append(row)
    return rows


def summarize(rows):
    by_alert = defaultdict(list)
    for row in rows:
        by_alert[row["alert"]].append(row)
    out = []
    for alert in sorted(by_alert):
        group = by_alert[alert]
        times = [int(r["detect_s"]) for r in group]
        modes = defaultdict(list)
        for r in group:
            modes[r["mode"]].append(int(r["detect_s"]))
        out.append({
            "alert": alert,
            "n": len(times),
            "min": min(times),
            "median": statistics.median(times),
            "max": max(times),
            "by_mode": {m: statistics.median(v) for m, v in sorted(modes.items())},
            "scenarios": sorted({r["scenario"] for r in group}),
        })
    return out


def main(argv):
    args = argv[1:]
    exclude = set()
    while args and args[0] == "--exclude":
        if len(args) < 2:
            break
        exclude.add(args[1])
        args = args[2:]
    if not args:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    summary = summarize(first_incidents(args, exclude))
    modes = sorted({m for s in summary for m in s["by_mode"]})
    print("| Alert | First incidents | Min | Median | Max | "
          + " | ".join(f"Median, {m}" for m in modes) + " | Scenarios |")
    print("|---" * (6 + len(modes)) + "|")
    for s in summary:
        per_mode = " | ".join(
            f"{s['by_mode'][m]:g} s" if m in s["by_mode"] else "-" for m in modes)
        print(f"| {s['alert']} | {s['n']} | {s['min']} s | {s['median']:g} s | "
              f"{s['max']} s | {per_mode} | {', '.join(s['scenarios'])} |")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
