#!/usr/bin/env python3
"""Run Promtail's real pipeline stages on sample log lines and check the labels.

`promtail -check-syntax` only checks that promtail.yml parses. It can't tell that
the `level` label is never set, which is what happened to the healer's logs: the
pipeline used a JSON stage, but the healer logs plain text (#102).

This script takes the `pipeline_stages:` block from infra/promtail/promtail.yml
as it is, puts it in a small config that reads from stdin with a fixed `service`
label (instead of Docker discovery), and runs `promtail --stdin --dry-run` once
per service. Dry run prints each line with its labels and sends nothing.

For every sample line it checks:
- the `level` label (or that there is none)
- the line itself comes out unchanged

Usage: check_promtail_pipeline.py [repo root]
Needs Docker. Exit code 1 if any check fails.
"""
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

PROMTAIL_CONFIG = Path("infra/promtail/promtail.yml")
IMAGE = "grafana/promtail:3.5.0"
TIMEOUT_SECONDS = 60
FILLER = "strata-pipeline-check-filler"

# (service label, log line, expected level or None)
CASES = [
    # Target services: Logback JSON, copied from a live run
    ("order-service",
     '{"timestamp":"2026-12-07T22:14:07.590384333Z","message":"Starting OrderServiceApplication",'
     '"logger_name":"edu.neu.strata.order.OrderServiceApplication","thread_name":"main",'
     '"level":"INFO","service":"order-service"}',
     "INFO"),
    ("order-service",
     '{"timestamp":"2026-12-07T22:20:01.1Z","message":"Order failed","level":"ERROR","service":"order-service"}',
     "ERROR"),
    ("inventory-service",
     '{"timestamp":"2026-12-07T22:20:01.1Z","message":"Slow query","level":"WARN","service":"inventory-service"}',
     "WARN"),
    # Spring Boot banner, printed before Logback starts: not JSON, no level
    ("order-service", r"  .   ____          _            __ _ _", None),
    # Healer: Spring Boot plain format. INFO is padded to 5 characters.
    ("strata-healer",
     "2026-12-07T22:14:12.724Z  INFO 1 --- [strata-healer] [           main] "
     "e.n.s.healer.StrataHealerApplication     : Starting StrataHealerApplication",
     "INFO"),
    ("strata-healer",
     "2026-12-07T22:20:01.100Z  WARN 1 --- [strata-healer] [nio-9000-exec-1] "
     "e.n.s.h.orchestration.HealingOrchestrator : Verification timed out",
     "WARN"),
    ("strata-healer",
     "2026-12-07T22:20:01.100Z ERROR 1 --- [strata-healer] [nio-9000-exec-1] "
     "e.n.s.h.execution.DockerActionExecutor   : Restart failed level=INFO",
     "ERROR"),
    # Stack trace lines and the banner get no level
    # (Stack frames start with a tab, which Promtail's stdin mode trims, so this
    # uses the "Caused by" line of a trace instead.)
    ("strata-healer", "Caused by: java.net.SocketTimeoutException: Read timed out", None),
    ("strata-healer", r" :: Spring Boot ::                (v3.3.5)", None),
    # Services outside the match selectors are left alone, even with a level in the line
    ("nginx", '{"level":"ERROR","msg":"not parsed for nginx"}', None),
    ("prometheus", 'time=2026-12-07T22:14:00Z level=ERROR msg="not parsed"', None),
]

HEADER = """server:
  disable: true
positions:
  filename: /tmp/positions.yaml
clients:
  - url: http://127.0.0.1:1/loki/api/v1/push
scrape_configs:
  - job_name: pipeline-check
    static_configs:
      - labels:
          service: {service}
"""

# Dry run output: "<timestamp>\t{label="value", ...}<optional tab><line>". Promtail
# sometimes leaves out the tab after the timestamp ("...+0000{service=...}"), so the
# timestamp is "anything up to the first tab or brace". Requiring the tab made those
# lines go unread: the check then waited for them until the 60 s timeout, or read the
# log line's own JSON as the labels (the flaky "service label None" failures in CI).
OUTPUT_LINE = re.compile(r"^[^\t{]+\t?\{([^}]*)\}\t?(.*)$")
LABEL = re.compile(r'(\w+)="((?:[^"\\]|\\.)*)"')


def pipeline_stages(text):
    """Return the `pipeline_stages:` block of the first scrape config, as text."""
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if l.strip() == "pipeline_stages:"), None)
    if start is None:
        sys.exit(f"no pipeline_stages in {PROMTAIL_CONFIG}")
    indent = len(lines[start]) - len(lines[start].lstrip())
    block = [lines[start]]
    for line in lines[start + 1:]:
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        block.append(line)
    return "\n".join(block) + "\n"


def run_promtail(workdir, service, stages, log_lines):
    config = workdir / f"{service}.yml"
    config.write_text(HEADER.format(service=service) + stages)
    proc = subprocess.Popen(
        ["docker", "run", "--rm", "-i", "-v", f"{workdir}:/c", IMAGE,
         f"-config.file=/c/{config.name}", "--stdin", "--dry-run", "-log.level=warn"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    # Promtail stops as soon as stdin closes and can drop the line it was still
    # working on, and with stdin open it can hold the last line back. So after the
    # real lines, keep sending filler lines until every real line has been printed.
    timer = threading.Timer(TIMEOUT_SECONDS, proc.kill)
    timer.start()
    done = threading.Event()

    def feed():
        try:
            proc.stdin.write("\n".join(log_lines) + "\n")
            proc.stdin.flush()
            while not done.wait(0.2):
                proc.stdin.write(FILLER + "\n")
                proc.stdin.flush()
        except (BrokenPipeError, ValueError):
            pass

    feeder = threading.Thread(target=feed, daemon=True)
    feeder.start()
    out = []
    for line in proc.stdout:
        m = OUTPUT_LINE.match(line.rstrip("\n"))
        if m and m.group(2) != FILLER:
            out.append((dict(LABEL.findall(m.group(1))), m.group(2)))
            if len(out) == len(log_lines):
                break
    done.set()
    feeder.join()
    proc.stdin.close()
    proc.wait()
    timer.cancel()
    if len(out) < len(log_lines):
        sys.exit(f"promtail printed {len(out)} of {len(log_lines)} lines for {service} "
                 f"(exit {proc.returncode}):\n{proc.stderr.read()}")
    return out


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    stages = pipeline_stages((root / PROMTAIL_CONFIG).read_text())

    by_service = {}
    for service, line, level in CASES:
        by_service.setdefault(service, []).append((line, level))

    # The temp folder sits under target/ so Docker can mount it (Colima only
    # shares the home folder) and git ignores it.
    (root / "target").mkdir(exist_ok=True)
    failures = 0
    with tempfile.TemporaryDirectory(dir=root / "target") as tmp:
        for service, cases in by_service.items():
            got = run_promtail(Path(tmp), service, stages, [line for line, _ in cases])
            for (line, want), (labels, out_line) in zip(cases, got):
                level = labels.get("level")
                short = line if len(line) <= 70 else line[:67] + "..."
                problems = []
                if level != want:
                    problems.append(f"level {level!r}, want {want!r}")
                if labels.get("service") != service:
                    problems.append(f"service label {labels.get('service')!r}")
                if out_line != line:
                    problems.append("line was changed")
                if problems:
                    failures += 1
                    print(f"FAIL {service}: {short!r}: {'; '.join(problems)}")
                else:
                    print(f"ok   {service}: level={want or '-'}: {short!r}")

    print(f"\n{len(CASES) - failures} of {len(CASES)} lines passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
