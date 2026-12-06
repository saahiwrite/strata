#!/usr/bin/env python3
"""Live check of how Alertmanager sends alerts to the healer.

promtool tests the alert rules and amtool tests the routes, but neither shows
what reaches the healer's webhook and when. This runs the real
infra/alertmanager/alertmanager.yml in a container, points its webhook
(http://strata-healer:9000/api/alerts) at a small fake healer on this machine,
pushes alerts the way Prometheus does, and records every webhook call.

Checks:
  AM-1  first alert of a group is sent after group_wait (5s)
  AM-2  group_by [alertname, service]: 3 alerts -> 3 separate calls, 1 alert each
  AM-3  a new alert joining a group is sent at the next group_interval tick (<= 30s)
  AM-4  a group that stays firing is sent again after repeat_interval (5m)
  AM-5  send_resolved: a resolved alert reaches the healer with status "resolved"

Takes about 6 minutes, because repeat_interval is 5m. Needs Docker and port 9000 free.
Usage: python3 infra/alertmanager/tests/notify_check.py
(On a laptop, run it under `caffeinate -i` so sleep does not stop the timers.)
"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

IMAGE = "prom/alertmanager:v0.28.1"
NAME = "strata-am-notify-check"
AM_PORT = 19093
AM = f"http://localhost:{AM_PORT}"
CONFIG_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

calls = []  # (seconds since start, payload)
lock = threading.Lock()
T0 = time.monotonic()


def now():
    return time.monotonic() - T0


class FakeHealer(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        p = json.loads(body)
        with lock:
            calls.append((now(), self.path, p))
        print(f"  {now():6.1f}s  webhook: {p['status']} {p['groupLabels']} ({len(p['alerts'])} alert(s))",
              flush=True)
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


STARTS = {}


def alert(name, service, instance, resolved=False):
    t = datetime.now(timezone.utc)
    start = STARTS.setdefault((name, service, instance), t - timedelta(seconds=1))
    ends = t if resolved else t + timedelta(minutes=3)
    return {
        "labels": {"alertname": name, "service": service, "instance": instance,
                   "container": instance.split(":")[0], "severity": "critical"},
        "annotations": {"summary": f"{name} on {service} (notify check)"},
        "startsAt": start.isoformat(),
        "endsAt": ends.isoformat(),
    }


def push(alerts):
    req = urllib.request.Request(f"{AM}/api/v2/alerts", data=json.dumps(alerts).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    urllib.request.urlopen(req, timeout=5).read()


def calls_for(name, service):
    with lock:
        return [(t, p) for t, _, p in calls
                if p["groupLabels"] == {"alertname": name, "service": service}]


def wait_until(cond, limit, refresh=None):
    end = time.monotonic() + limit
    last = 0.0
    while time.monotonic() < end:
        if refresh and time.monotonic() - last >= 15:
            refresh()
            last = time.monotonic()
        r = cond()
        if r:
            return r
        time.sleep(0.5)
    return None


def main():
    server = HTTPServer(("0.0.0.0", 9000), FakeHealer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
    subprocess.run(["docker", "run", "-d", "--name", NAME,
                    "--add-host", "strata-healer:host-gateway",
                    "-p", f"{AM_PORT}:9093", "-v", f"{CONFIG_DIR}:/etc/alertmanager:ro",
                    IMAGE, "--config.file=/etc/alertmanager/alertmanager.yml",
                    "--cluster.listen-address="], check=True, capture_output=True)
    results = []
    try:
        if not wait_until(lambda: _ready(), 30):
            sys.exit("Alertmanager did not become ready")

        a1 = ("ServiceDown", "order-service", "order-service:8080")
        b = ("ServiceDown", "inventory-service", "inventory-service:8080")
        c = ("HighLatency", "order-service", "order-service:8080")
        a2 = ("ServiceDown", "order-service", "order-service-2:8080")
        firing = [a1, b, c]

        def refresh():
            push([alert(*x) for x in firing])

        global T0
        T0 = time.monotonic()
        refresh()

        # AM-1 and AM-2
        got = wait_until(lambda: all(calls_for(x[0], x[1]) for x in [a1, b, c]), 20, refresh)
        firsts = {x: calls_for(x[0], x[1])[0] for x in [a1, b, c]} if got else {}
        t_first = max(t for t, _ in firsts.values()) if firsts else None
        results.append(("AM-1", "first call after group_wait (5s)",
                        f"{min(t for t, _ in firsts.values()):.1f}s to {t_first:.1f}s" if firsts else "no call in 20s",
                        bool(firsts) and 4 <= t_first <= 8))
        sizes = [len(p["alerts"]) for _, p in firsts.values()]
        with lock:
            n = len(calls)
        results.append(("AM-2", "3 groups -> 3 calls, 1 alert each",
                        f"{n} calls, alerts per call {sizes}", n == 3 and sizes == [1, 1, 1]))

        # AM-3: a second order-service replica goes down 20s later
        time.sleep(20)
        t_join = now()
        firing.append(a2)
        refresh()
        got = wait_until(lambda: [x for x in calls_for(*a1[:2]) if len(x[1]["alerts"]) == 2], 40, refresh)
        if got:
            delay = got[0][0] - t_join
            since_first = got[0][0] - firsts[a1][0]
            obs = f"sent {delay:.1f}s after it joined, {since_first:.1f}s after the group's first call, 2 alerts"
        else:
            obs, since_first = "not sent within 40s", None
        results.append(("AM-3", "new alert in a group sent at next group_interval tick", obs,
                        bool(got) and 28 <= since_first <= 33))

        # AM-4: inventory-service stays firing, nothing changes in its group
        got = wait_until(lambda: calls_for(*b[:2])[1:], 400, refresh)
        if got:
            gap = got[0][0] - firsts[b][0]
            obs = f"second call {gap:.1f}s after the first, still status firing" \
                if got[0][1]["status"] == "firing" else f"second call at {gap:.1f}s but status {got[0][1]['status']}"
        else:
            gap, obs = None, "no repeat within 400s"
        results.append(("AM-4", "still-firing group sent again after repeat_interval (5m)", obs,
                        bool(got) and 300 <= gap <= 335 and got[0][1]["status"] == "firing"))

        # AM-5: inventory-service recovers
        firing.remove(b)
        t_res = now()
        push([alert(*b, resolved=True)])
        got = wait_until(lambda: [x for x in calls_for(*b[:2]) if x[1]["status"] == "resolved"], 45, refresh)
        if got:
            p = got[0][1]
            obs = f"sent {got[0][0] - t_res:.1f}s after resolve, status {p['status']}, alert endsAt set"
            ok = p["alerts"][0]["status"] == "resolved" and got[0][0] - t_res <= 31
        else:
            obs, ok = "no resolved call within 45s", False
        results.append(("AM-5", "resolved alert sent to the healer (send_resolved)", obs, ok))

        with lock:
            paths = {p for _, p, _ in calls}
        results.append(("AM-6", "every call goes to /api/alerts", f"paths {sorted(paths)}",
                        paths == {"/api/alerts"}))
    finally:
        try:
            push([alert(*x, resolved=True) for x in [a1, a2, b, c]])
        except Exception:
            pass
        subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
        server.shutdown()

    print("| ID | Check | Observed | Result |")
    print("|---|---|---|---|")
    for rid, what, obs, ok in results:
        print(f"| {rid} | {what} | {obs} | {'Pass' if ok else 'FAIL'} |")
    with lock:
        print(f"\n{len(calls)} webhook calls in {now():.0f}s")
    sys.exit(0 if all(r[3] for r in results) else 1)


def _ready():
    try:
        return urllib.request.urlopen(f"{AM}/-/ready", timeout=2).status == 200
    except Exception:
        return False


if __name__ == "__main__":
    main()
