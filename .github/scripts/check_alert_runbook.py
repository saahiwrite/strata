#!/usr/bin/env python3
"""Check that the alert rules, the alert runbook and the healer rules agree.

Three files talk about the same alerts, and nothing linked them until now:

- infra/prometheus/alerts.yml           the Prometheus alert rules
- docs/runbook/alerts.md                what to do when each alert fires
- strata-healer/src/main/resources/rules.yaml   which healer rule acts on which alert

A renamed alert would stop the healer from matching it without any test failing,
and a new alert or healer rule could ship with no runbook entry. This script checks:

1. every alert has a `severity` of critical or warning, a summary and a description
2. every alert has a runbook heading "## <Alert> (<severity>)" with the same severity,
   and every such heading is for an alert that exists
3. every `alertName` in the healer rules is an alert in alerts.yml
4. every healer rule id appears in the runbook in backticks, and every rule the
   runbook names (written as rule `id` or `id` rule) exists
5. when the runbook says "there is no rule for <Alert>", no healer rule uses it

Usage: check_alert_runbook.py [repo root]
Exit code 1 if any check fails.
"""
import re
import sys
from pathlib import Path

ALERTS = Path("infra/prometheus/alerts.yml")
RUNBOOK = Path("docs/runbook/alerts.md")
HEALER_RULES = Path("strata-healer/src/main/resources/rules.yaml")
SEVERITIES = {"critical", "warning"}


def read_alerts(text):
    """Return {alert name: {"severity": str|None, "summary": bool, "description": bool}}.

    Plain line matching instead of a YAML parser, so the script runs on a bare
    runner. promtool already checks that the file is valid YAML and PromQL.
    """
    alerts = {}
    current = None
    for line in text.splitlines():
        m = re.match(r"\s*-\s*alert:\s*(\S+)", line)
        if m:
            current = {"severity": None, "summary": False, "description": False}
            alerts[m.group(1)] = current
            continue
        if current is None:
            continue
        m = re.match(r"\s*severity:\s*(\S+)", line)
        if m:
            current["severity"] = m.group(1).strip("\"'")
        if re.match(r"\s*summary:\s*\S", line):
            current["summary"] = True
        if re.match(r"\s*description:\s*\S", line):
            current["description"] = True
    return alerts


def read_healer_rules(text):
    """Return a list of (rule id, alert name) in file order."""
    rules = []
    rule_id = None
    for line in text.splitlines():
        m = re.match(r"\s*-\s*id:\s*(\S+)", line)
        if m:
            rule_id = m.group(1)
            continue
        m = re.match(r"\s*alertName:\s*(\S+)", line)
        if m and rule_id is not None:
            rules.append((rule_id, m.group(1)))
            rule_id = None
    return rules


def check(root):
    errors = []
    alerts = read_alerts((root / ALERTS).read_text())
    runbook = (root / RUNBOOK).read_text()
    rules = read_healer_rules((root / HEALER_RULES).read_text())

    if not alerts:
        errors.append(f"{ALERTS}: no alerts found")

    # 1. labels and annotations
    for name, info in alerts.items():
        if info["severity"] not in SEVERITIES:
            errors.append(f"{ALERTS}: {name} has severity {info['severity']!r}, "
                          f"expected one of {sorted(SEVERITIES)}")
        for key in ("summary", "description"):
            if not info[key]:
                errors.append(f"{ALERTS}: {name} has no {key} annotation")

    # 2. runbook headings
    headings = dict(re.findall(r"^## (\w+) \((critical|warning)\)\s*$", runbook, re.M))
    for name, info in alerts.items():
        if name not in headings:
            errors.append(f"{RUNBOOK}: no '## {name} ({info['severity']})' section")
        elif headings[name] != info["severity"]:
            errors.append(f"{RUNBOOK}: {name} is '{headings[name]}' in the runbook "
                          f"but '{info['severity']}' in alerts.yml")
    for name in headings:
        if name not in alerts:
            errors.append(f"{RUNBOOK}: section for {name}, which is not in alerts.yml")

    # 3. healer rules point at real alerts
    for rule_id, alert in rules:
        if alert not in alerts:
            errors.append(f"{HEALER_RULES}: rule {rule_id} matches alertName {alert}, "
                          f"which is not in alerts.yml, so it can never fire")

    # 4. rule ids in the runbook
    rule_ids = {rule_id for rule_id, _ in rules}
    named = set(re.findall(r"rule `([a-z0-9-]+)`", runbook))
    named |= set(re.findall(r"`([a-z0-9-]+)` rule", runbook))
    backticked = set(re.findall(r"`([^`\n]+)`", runbook))
    for rule_id in sorted(rule_ids - backticked):
        errors.append(f"{RUNBOOK}: healer rule {rule_id} is not mentioned")
    for rule_id in sorted(named - rule_ids):
        errors.append(f"{RUNBOOK}: names rule {rule_id}, which is not in rules.yaml")

    # 5. "there is no rule for X" must still be true
    alerts_with_rules = {alert for _, alert in rules}
    for alert in re.findall(r"there is no rule for (\w+)", runbook, re.I):
        if alert in alerts_with_rules:
            errors.append(f"{RUNBOOK}: says there is no rule for {alert}, "
                          f"but rules.yaml has one")

    return alerts, rules, errors


def main():
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    alerts, rules, errors = check(root)
    for e in errors:
        print(f"FAIL {e}")
    if errors:
        print(f"{len(errors)} problem(s)")
        return 1
    with_rule = sorted({alert for _, alert in rules})
    print(f"OK: {len(alerts)} alerts, each with a runbook section; "
          f"{len(rules)} healer rules on {', '.join(with_rule)}, all in the runbook")
    return 0


if __name__ == "__main__":
    sys.exit(main())
