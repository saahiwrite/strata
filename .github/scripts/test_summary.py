#!/usr/bin/env python3
"""Print a test results table from the Surefire and Failsafe reports (#87).

Usage: python3 .github/scripts/test_summary.py [repo root]
Reads */target/surefire-reports/TEST-*.xml (unit tests) and
*/target/failsafe-reports/TEST-*.xml (*IT tests), written by `mvn verify`,
and prints a Markdown table (one row per module and kind plus a total) for
the GitHub job summary. Failing tests are listed under the table with the
first line of their message. Exits 1 if any test failed or had an error.
"""
import glob
import os
import sys
import xml.etree.ElementTree as ET

KINDS = (("surefire-reports", "unit"), ("failsafe-reports", "IT"))


def read_suite(path):
    """Return (tests, failures, errors, skipped, seconds, failed) for one report file.

    failed is a list of (test name, first line of the message).
    """
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    tests = failures = errors = skipped = 0
    seconds = 0.0
    failed = []
    for suite in suites:
        tests += int(suite.get("tests", 0))
        failures += int(suite.get("failures", 0))
        errors += int(suite.get("errors", 0))
        skipped += int(suite.get("skipped", 0))
        seconds += float(suite.get("time", 0) or 0)
        for case in suite.findall("testcase"):
            for tag in ("failure", "error"):
                problem = case.find(tag)
                if problem is not None:
                    name = f"{case.get('classname', '?')}.{case.get('name', '?')}"
                    message = (problem.get("message") or problem.get("type") or tag).strip()
                    failed.append((name, message.splitlines()[0] if message else tag))
    return tests, failures, errors, skipped, seconds, failed


def collect(root):
    """Return {(module, kind): [tests, failures, errors, skipped, seconds]} and the failed list."""
    rows = {}
    failed = []
    for folder, kind in KINDS:
        pattern = os.path.join(root, "**", "target", folder, "TEST-*.xml")
        for path in sorted(glob.glob(pattern, recursive=True)):
            module = os.path.relpath(path, root).split(os.sep + "target" + os.sep)[0]
            *counts, suite_failed = read_suite(path)
            row = rows.setdefault((module, kind), [0, 0, 0, 0, 0.0])
            for i, value in enumerate(counts):
                row[i] += value
            failed.extend(suite_failed)
    return rows, failed


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    rows, failed = collect(root)
    if not rows:
        print("No test reports found. Did `mvn verify` run?")
        return 1

    print("| Module | Kind | Tests | Failed | Errors | Skipped | Time |")
    print("|---|---|---|---|---|---|---|")
    total = [0, 0, 0, 0, 0.0]
    for (module, kind), row in sorted(rows.items()):
        print(f"| {module} | {kind} | {row[0]} | {row[1]} | {row[2]} | {row[3]} | {row[4]:.1f}s |")
        for i in range(5):
            total[i] += row[i]
    print(f"| **Total** | | **{total[0]}** | **{total[1]}** | **{total[2]}** | **{total[3]}** | **{total[4]:.1f}s** |")

    if failed:
        print()
        print(f"**Failing tests ({len(failed)}):**")
        print()
        for name, message in failed:
            print(f"- `{name}`: {message[:200]}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
