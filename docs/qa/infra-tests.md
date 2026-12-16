# QA: monitoring, alerts, verifier, docker-proxy and CI

Part of the Phase 4 QA document (#82). This covers Shivani's area: Prometheus
alert rules, Alertmanager, Loki/Promtail/Grafana, the recovery verifier, the
Docker socket proxy and CI. The other sections of the QA doc cover the healer
rules, policy and target services.

Every result below comes from a real run on 2026-11-27, on main at `4d073da`.
QA-INF-23 and QA-INF-29 to QA-INF-31 were run again on 2026-11-30 for the proxy fix (#89).
QA-INF-32 and QA-INF-33 were run on 2026-12-01. QA-INF-34 to QA-INF-41 were run on 2026-12-02. QA-INF-12 and QA-INF-42 were run again on 2026-12-04. QA-INF-43 to QA-INF-46 were run on 2026-12-04, on main at `4c4b97e`. QA-INF-47 and QA-INF-48 were run on 2026-12-05, on main at `9dab100`. QA-INF-49 to QA-INF-54 were run on 2026-12-06, on main at `fb1abcf`. QA-INF-55 and QA-INF-56 were run on 2026-12-07, on main at `2bc835b` plus the #102 fix. QA-INF-57 to QA-INF-63 were run on 2026-12-08 from a fresh clone of main at `1b6db6a`. QA-INF-64 to QA-INF-68 were worked out on 2026-12-16 from the benchmark CSVs on main at `607c8e4` (runs from 2026-12-10, #109).

## How we test this part

- **Alert rules: unit tests with promtool.** `promtool test rules` feeds fake
  time series into the rules and checks which alerts fire and when. This is fast,
  needs no running services, and tests the exact thresholds and `for:` times.
- **Verifier and Docker client: JUnit unit tests.** `PrometheusClient` runs against
  a fake HTTP server. `PrometheusRecoveryVerifier` gets a stub client and a fake
  clock, so timeouts are tested without waiting.
- **Integration tests (Testcontainers).** `CrashRecoveryIT` runs the healer against
  real containers: crash a service, the healer restarts it, the verifier confirms it.
- **Live checks on the Compose stack.** Things unit tests can't show: all targets
  scraped, logs reaching Loki, the proxy's allow list, and the real time from a
  crash to an alert to recovery.
- **CI.** Every push and PR runs `mvn -B verify` (unit tests, ITs, JaCoCo) and the
  infra job (promtool, amtool, `docker compose config`, the docker-proxy allow list check).

## Scope

Tested: the 5 alert rules (ServiceDown, HighErrorRate, HighLatency, HighMemory,
GatewayDown), Prometheus and Alertmanager config, `PrometheusClient`,
`PrometheusRecoveryVerifier`, `VerificationConfig`, `FreshConnectionDockerHttpClient`,
the docker-proxy allow list, Loki log intake, Grafana provisioning, CI jobs.

Not tested here:
- Promtail parsing of every log field. We check that logs from every container arrive
  (QA-INF-19) and that the `level` label is set right (QA-INF-55, QA-INF-56), nothing else.
- Grafana panel contents. We check the dashboard is provisioned and that every
  query parses (QA-INF-33), not that each panel shows the right numbers.
  The healer metrics row (#64) is not merged yet.
- What the healer does with a repeated or resolved notification. QA-INF-49 to
  QA-INF-54 check what Alertmanager sends and when; the healer's handling of it
  is in the healer section.
- Load and long-running tests. The benchmark (#46, `docs/benchmark/`) covers repeated runs.

## Environment

| Item | Version |
|---|---|
| OS | macOS 27.0.1 (Apple silicon); CI runs on ubuntu-latest |
| Docker | Colima 0.10.3 (3 GB VM), Docker Engine 29.5.2, Compose 5.7.0 |
| Java / Maven | Java 21 (Temurin in CI, 21.0.1 locally), Maven 3.10.0 |
| Prometheus / promtool | prom/prometheus v3.5.0 |
| Alertmanager / amtool | prom/alertmanager v0.28.1 |
| Grafana | 12.0.0 |
| Loki / Promtail | grafana/loki 3.5.0, grafana/promtail 3.5.0 |
| Blackbox exporter | prom/blackbox-exporter v0.27.0 |
| Docker proxy | tecnativa/docker-socket-proxy v0.5.0 |
| Test tools | JUnit 5, Testcontainers, JaCoCo, curl (curlimages/curl 8.11.1) |
| Test data | Series written in `infra/prometheus/tests/alerts-test.yml`; fake Prometheus HTTP server in `PrometheusClientTest` |

## Test cases

### Alert rules (promtool)

Run: `promtool test rules infra/prometheus/tests/alerts-test.yml`

| ID | Test | Req | Expected | Observed | Status |
|---|---|---|---|---|---|
| QA-INF-01 | order-service stops being scraped at 30s; check at 35s and 45s | FR2 | Pending at 35s (down 5s). Firing at 45s with `service` and `container` labels. inventory-service quiet. | As expected | Pass |
| QA-INF-02 | Service down since the start (still booting) | FR2 | No ServiceDown at 35s or 55s, so the healer doesn't restart a service that is just starting | No alert | Pass |
| QA-INF-03 | Prometheus itself down | FR2 | No ServiceDown (not a target service) | No alert | Pass |
| QA-INF-04 | 50% 5xx on order-service, 10% on inventory-service, plus actuator and /chaos traffic | FR2 | HighErrorRate fires for order-service only. Actuator and /chaos calls are ignored. | As expected | Pass |
| QA-INF-05 | Every order-service request takes 2s, inventory-service under 0.1s | FR2 | HighLatency pending at 20s, firing at 2m for order-service only. Slow /chaos calls ignored. | As expected | Pass |
| QA-INF-06 | No traffic at all | FR2 | p95 is NaN, so no HighLatency | No alert | Pass |
| QA-INF-07 | order-service heap ~90% full, inventory-service ~39% | FR2 | HighMemory pending at 10s, firing at 2m for order-service only. Pools with max -1 and non-heap ignored. | As expected | Pass |
| QA-INF-08 | Nginx probe fails from 30s | FR2 | GatewayDown pending at 40s, firing at 50s. ServiceDown does not fire for the gateway. | As expected | Pass |
| QA-INF-09 | Gateway never came up | FR2 | No GatewayDown | No alert | Pass |
| QA-INF-10 | `promtool check config` and `amtool check-config` | FR2 | Both configs valid | "SUCCESS: 5 rules found"; Alertmanager config valid, 1 receiver | Pass |
| QA-INF-34 | order-service misses 2 scrapes (30s, 35s), back at 40s | FR2 | No ServiceDown (down less than the 10s `for:`) | No alert at 35s or 45s | Pass |
| QA-INF-35 | order-service down from 30s to 55s, back at 60s | FR2 | ServiceDown firing at 50s, gone at 65s so Alertmanager sends "resolved" | As expected | Pass |
| QA-INF-36 | order-service down for more than 10 minutes | FR2 | Documents current behaviour: firing at 9m, gone at 11m because the 10m "was up" guard no longer finds an up sample | As expected. See note below the table | Pass (limitation) |
| QA-INF-37 | order-service at exactly 20% 5xx, inventory-service at 25% (502s) | FR2 | Only inventory-service fires (the rule is `> 0.2`, not `>=`) | As expected, "25% of requests" | Pass |
| QA-INF-38 | No requests at all on order-service; inventory-service gets only 404s | FR2 | No HighErrorRate (0/0 is NaN; 4xx are not server errors) | No alert | Pass |
| QA-INF-39 | order-service at 50% 5xx, errors stop at 60s | FR2 | Firing at 55s, gone by 3m once the 1m rate window is clean | As expected | Pass |
| QA-INF-40 | order-service heap at ~70% for 10s, then back to ~20% after a GC | FR2 | No HighMemory (above 50% for less than 15s) | No alert at 40s or 2m | Pass |
| QA-INF-41 | Gateway probe fails at 30s, 35s and 40s, passes at 45s | FR2 | No GatewayDown (less than 15s) | No alert at 40s or 50s | Pass |

To check that QA-INF-34 to QA-INF-41 really test the boundaries, each rule was
loosened on purpose in a copy of `alerts.yml` and the tests run against it:
`>= 0.2` instead of `> 0.2`, ServiceDown `for: 5s`, GatewayDown and HighMemory
`for: 10s`, a 30m guard instead of 10m, and counting 4xx as errors. Every change
made at least one of the new tests fail. A test for heap pools that all report
max -1 was dropped, because it passed with or without the `> 0` filter, so it
proved nothing.

Note on QA-INF-36: ServiceDown only fires for a service that was up in the last
10 minutes, so the alert clears by itself after a service has been down that
long. The healer acts within the first minute, so this only matters when a
human has to fix it (escalated incident, or the healer is stopped). Alertmanager
then sends "resolved" even though the service is still down. The runbook says
this. We kept the rule as it is: it is what stops alerts during startup.

### Verifier and Docker client (JUnit)

Run: `mvn -B verify` (all modules). Counts are per test class.

| ID | Test | Req | Expected | Observed | Status |
|---|---|---|---|---|---|
| QA-INF-11 | `PrometheusClientTest` (14 tests): vector result, empty result, NaN, +Inf/-Inf, bad query, HTTP 500, non-vector result, empty body, error status with and without an `error` field, missing status, missing or non-numeric value, Prometheus unreachable | FR9 | Values parsed; every error becomes a `PrometheusException` with Prometheus's message | 14/14 pass (after the D-4 fix) | Pass |
| QA-INF-12 | `PrometheusRecoveryVerifierTest` (14 tests): 3 healthy checks in a row = recovered; still down until timeout = not recovered; one bad check resets the count; error rate above the limit is unhealthy; no traffic counts as no errors; every instance must be up; no `up` series is unhealthy | FR9 | Verdicts as listed | 14/14 pass | Pass |
| QA-INF-13 | Same class: Prometheus error keeps trying; queries use the `service` label and skip actuator/chaos; service names with quotes or braces are rejected (PromQL injection); interrupt stops waiting; bad settings rejected | FR4, FR9 | As listed | Included in the 14 above, all pass | Pass |
| QA-INF-42 | Same class: timeout shorter than one poll still does one check and no sleep; zero timeout with 1 required check recovers on the first look; negative poll interval, negative max error rate and a null client are rejected; the public constructor really sleeps between checks | FR9 | As listed | All pass; verifier now 52/52 lines and 32/32 branches | Pass |
| QA-INF-14 | `VerificationConfigTest` (2 tests): default wiring; a bad setting stops startup | FR9 | Verifier built with defaults; a max error rate of 2 fails startup | 2/2 pass | Pass |
| QA-INF-15 | `FreshConnectionDockerHttpClientTest` (4 tests): every request sends `Connection: close`; other headers and body kept; hijacked streams left alone; close closes the real client | FR7 | As listed | 4/4 pass | Pass |
| QA-INF-16 | `CrashRecoveryIT` (Testcontainers): crash a real service container, healer restarts it, verifier confirms | FR7, FR9 | Incident resolved as recovered | 1/1 pass, 10.7s | Pass |

### Live checks on the Compose stack

Run: `docker compose up -d --build`, then curl against the published ports. The
proxy checks run curl in a container on the `strata_docker-api` network,
the same network the healer uses.

| ID | Test | Req | Expected | Observed | Status |
|---|---|---|---|---|---|
| QA-INF-17 | Prometheus targets after a cold start | FR1 | prometheus, order-service, inventory-service and gateway all `up` | All 4 up; 139s from `compose up` (includes image build) | Pass |
| QA-INF-18 | Rules loaded in the running Prometheus | FR2 | 5 rules | ServiceDown, HighErrorRate, HighLatency, HighMemory, GatewayDown | Pass |
| QA-INF-19 | Logs from every container reach Loki | FR3 | Every container shows up as a `container` label | 12 of 12 containers listed | Pass |
| QA-INF-56 | `level` label in Loki per service (`/loki/api/v1/label/level/values`) | FR3 | Every service that logs a level has a `level` label | Before the fix: order-service ERROR/INFO/WARN, inventory-service INFO/WARN, strata-healer none (D-5). After recreating Promtail and restarting the healer: strata-healer INFO (38 lines in 10 min with a level, the banner without) | Pass |
| QA-INF-20 | Grafana up with the dashboard provisioned | FR12 | `/api/health` ok, "STRATA target services" dashboard present | database ok, Grafana 12.0.0, dashboard in the STRATA folder | Pass |
| QA-INF-21 | Proxy allows what the healer needs | FR7 | `GET /containers/json` = 200 | 200 | Pass |
| QA-INF-22 | Proxy blocks the rest | FR4 | 403 for `/images/json`, `/v1.43/images/json`, `/volumes`, `/info`, `/events`, `POST /build`, `POST /exec/{id}/start`, `GET /exec/{id}/json` | All 403 | Pass |
| QA-INF-23 | Proxy blocks creating an exec | FR4 | `POST /containers/{id}/exec` = 403 | First run (11-27): **201**, exec created (D-1). Retest 11-30 after #89: 403 | Pass (after fix) |
| QA-INF-24 | End to end: `docker stop` order-service | FR2, FR7, FR9 | Alert reaches Alertmanager, healer restarts the container, verifier confirms | ServiceDown in Alertmanager after 15s, container running again after 23s, verifier "recovered (3 healthy checks in a row)" 12.7s after the restart | Pass |
| QA-INF-29 | Proxy allow list check (`.github/scripts/check_docker_proxy.sh`, #89), 31 calls with names that don't exist | FR4, FR7 | The healer's 11 calls (list, inspect, create, start, stop, restart, remove, network connect/disconnect, ping, version) reach Docker. 20 others get 403: exec, archive read and write, export, logs, update, kill, pause, rename, attach, container and network prune, network create and delete, /exec, images, info, volumes, build | 31/31 as expected, 2.3s. With the old stock template 15 of the 31 fail, so the check catches D-1 | Pass |
| QA-INF-30 | Scale out and rollback calls through the proxy on a real throwaway container (#89) | FR7 | create 201, start 204, inspect 200, network connect and disconnect 200, restart 204, stop 204, remove 204; exec on it 403 | All as expected, container gone afterwards | Pass |
| QA-INF-31 | S01 on the stack with the new proxy rules (#89) | FR7, FR9 | Healer restarts order-service through the proxy, verifier confirms | Running again 20s after the crash, verifier "recovered (3 healthy checks in a row)" 12s after the restart, no 403 in the healer log | Pass |

#### Live alert timing (2026-12-04)

QA-INF-24 timed ServiceDown on the stack. These four do the same for the other
alerts, which until now only had promtool tests. A script polled Prometheus
(`/api/v1/alerts`) and Alertmanager (`/api/v2/alerts`) every 0.5s from the moment
of injection. For the error and latency cases it first sent 4 requests a second
through Nginx for 70s, so the 1m rate window was full of normal traffic, and kept
that traffic going. The healer was running, so the last column also says what it did.

| ID | Test | Req | Expected | Observed | Status |
|---|---|---|---|---|---|
| QA-INF-43 | HighErrorRate: `inject.sh error order-service 0.5` with steady traffic | FR2 | Pending once the 1m error ratio passes 20%, firing 30s later, in Alertmanager at the same time. Clears after reset once the bad minute leaves the window | Pending 21s, firing 51s (value 49%), in Alertmanager on the same poll. Cleared 34s after reset. Healer: ESCALATED (no rule acts on errors, as in S05) | Pass |
| QA-INF-44 | HighLatency: `inject.sh slow order-service 2000` with steady traffic | FR2 | Pending once p95 passes 1s, firing 30s later | Pending 10s, firing 40s (p95 2.1s), in Alertmanager on the same poll. Cleared 60s after reset (the full 1m window). Healer: scale out, RESOLVED | Pass |
| QA-INF-45 | HighMemory: `inject.sh memory inventory-service 5 256` | FR2 | Pending once heap passes 50%, firing 15s later | Pending 40s, firing 55s (heap 74%), in Alertmanager on the same poll. Cleared 9s after reset. Healer: ESCALATED (as in S12) | Pass |
| QA-INF-46 | GatewayDown: `docker stop strata-nginx-1`, then start it | FR2 | Pending at the next failed probe, firing 15s later. STRATA opens an incident but does not touch Nginx | Pending 5s, firing 20s, in Alertmanager on the same poll. Cleared 5s after `docker start`. Healer: ESCALATED with no action, so it left Nginx alone | Pass |

In all four the time from pending to firing matched the rule's `for:` exactly
(30s, 30s, 15s, 15s), and Alertmanager had the alert within the same 0.5s poll.
Each alert opened exactly one incident. The slowest part is always the 1m
`rate()` window: HighLatency took a full minute to clear after the reset.
GatewayDown is the first live test of S18's alert. The S18 benchmark run came
later (#109, 2026-12-10): GatewayDown fired in all three modes, see QA-INF-68.

#### Alertmanager delivery to the healer (2026-12-06)

promtool tests the rules and amtool tests the routes (QA-INF-48), but neither shows
what reaches the healer's webhook and when. `infra/alertmanager/tests/notify_check.py`
runs the real `alertmanager.yml` in a container, points `strata-healer:9000` at a
small fake healer on the host, pushes alerts to `/api/v2/alerts` the way Prometheus
does (refreshed every 15s), and records every webhook call. Alerts used:
ServiceDown on order-service and inventory-service, HighLatency on order-service,
then a second order-service instance (a scaled-out replica) going down 20s later.

| ID | Test | Req | Expected | Observed | Status |
|---|---|---|---|---|---|
| QA-INF-49 | First notification of a new group | FR2 | Sent after `group_wait` (5s) | All 3 groups sent at 5.0s | Pass |
| QA-INF-50 | Grouping by `[alertname, service]` | FR2 | 3 alerts with different alertname or service go out as 3 calls, 1 alert each, so the healer gets one alert per service | 3 calls, 1 alert each. ServiceDown and HighLatency on order-service were separate calls | Pass |
| QA-INF-51 | A new alert joins a group that was already sent | FR2 | Sent at the next `group_interval` tick (30s after the group's first call), with both alerts | Sent 10.0s after it joined, 30.0s after the first call, 2 alerts in the call | Pass |
| QA-INF-52 | A group stays firing with no change | FR2, FR9 | Sent again after `repeat_interval` (5m), so a fix that didn't work gets another look | Sent again 329.9s after the first call, status firing. Both other groups also repeated at 330s | Pass |
| QA-INF-53 | An alert resolves | FR2, FR9 | `send_resolved: true`: the healer gets a call with status `resolved` within one `group_interval` | Sent 29.7s after the resolve, status `resolved` on the call and the alert | Pass |
| QA-INF-54 | Webhook path | FR2 | Every call goes to `/api/alerts` | 8 calls in 366s, all to `/api/alerts`, all answered 200 | Pass |

The repeat came at 5m30s, not 5m. Alertmanager only checks `repeat_interval` on a
`group_interval` tick, and at the 300s tick slightly less than 300s had passed, so it
waited for the 330s tick. So a still-firing alert reaches the healer again 5m to
5m30s after the last call, not exactly 5m. The runbook said "every 5 minutes"; it
and the comment in `alertmanager.yml` now give 5m to 5m30s. Resolved calls can also take up to 30s for the same reason.

A first try of the script was thrown away because the Mac went to sleep during
the 5 minute wait and the timers stopped. The run above used `caffeinate -i`.

#### Detection time across the benchmark (2026-12-16)

The live checks above ran each alert once. The benchmark (#46, #109) ran S01-S18
in three healer modes: full, rules-only and off. `detect_s` in those CSVs is the
time from injection to the incident opening. That is all monitoring: the 5s
scrape and rule evaluation, the rule's `for:`, Alertmanager's 5s `group_wait`.
The healer mode does not touch any of it, so the same fault should be detected in
about the same time in every mode. `scenarios/detect_summary.py` reads the CSVs
and prints the first incident of each scenario per alert:

```
python3 scenarios/detect_summary.py --exclude S13 docs/benchmark/modes/*.csv
```

S13 (traffic spike) is left out: the spike takes minutes to cause anything (284s
to HighMemory in full mode, 233s to HighLatency in rules-only), so its time is
about the load, not the alert. Later incidents in one scenario are left out too,
because their time still counts from the first injection.

| Alert | First incidents | Min | Median | Max | Median, full | Median, off | Median, rules-only |
|---|---|---|---|---|---|---|---|
| ServiceDown | 11 | 12 s | 14 s | 20 s | 14 s | 16 s | 13 s |
| HighLatency | 10 | 29 s | 38 s | 48 s | 36 s | 39 s | 38 s |
| HighMemory | 2 | 42 s | 42.5 s | 43 s | 42 s | 43 s | - |
| HighErrorRate | 16 | 34 s | 45.5 s | 99 s | 57.5 s | 68 s | 37 s |
| GatewayDown | 3 | 19 s | 23 s | 42 s | 23 s | 19 s | 42 s |

(No HighMemory row for rules-only: in its S11, HighLatency fired first.)

| ID | What | Req. | Expected | Observed | Result |
|---|---|---|---|---|---|
| QA-INF-64 | ServiceDown, S01-S04, 3 modes | FR2 | `for:` 10s plus up to 15s of scrape, evaluation and `group_wait`, so 10-25s, about the same in every mode | 12-20s in all 11 first incidents. Medians 13s, 14s, 16s | Pass |
| QA-INF-65 | HighLatency, S08-S11, 3 modes | FR2 | p95 over 1s, then `for:` 30s, so under a minute, same in every mode | 29-48s in all 10. Medians 36s, 38s, 39s | Pass |
| QA-INF-66 | HighMemory, S11, full and off | FR2 | Heap over 50%, then `for:` 15s | 42s and 43s | Pass |
| QA-INF-67 | HighErrorRate, S05, S06, S14-S17, 3 modes | FR2 | Error ratio over 20% on the 1m rate, then `for:` 30s. At 100% errors that is about 35-45s; at 30% it is slower, since the 1m window has to fill up past 20% first | S05 (100%): 37s, 40s, 43s. S06 (30%): 88s, 91s, 99s, so slow but steady across modes. S15: 39s, 48s. S14 (bad deploy, includes the deploy itself): 68s, 75s. Two single slow cases: S16 off 73s (34s and 37s in the others) and S17 full 78s (36s and 39s) | Pass, 2 outliers |
| QA-INF-68 | GatewayDown, S18, 3 modes | FR2 | Probe fails at the next 5s scrape, then `for:` 15s, so about 20-25s, as in QA-INF-46 (firing at 20s) | 19s (off), 23s (full), 42s (rules-only) | Pass, 1 outlier |

What this shows: for the same fault, ServiceDown, HighLatency and HighMemory
are detected within a few seconds of each other in every mode, and inside the
times the rules allow. So the healer mode does not change detection, and the
MTTR differences in the benchmark come from the healer, not from monitoring.
S06 is slow in every mode (about 90s against about 40s for S05). That is the 1m
`rate()` window, not a bug: at 30% errors it takes most of a minute for the
ratio to pass 20%. Three single runs were slower than the other two modes by
30-40s (S16 off, S17 full, S18 rules-only). Each mode ran once, so I can't tell
if these are a pattern. Repeating S16-S18 a few times would tell. No defect
logged.

#### Fresh-clone check of the README (2026-12-08, #48)

Cloned main (`1b6db6a`) into a new folder under the home folder and followed
**Setup and Run** in the README word for word: `cp .env.example .env`,
`mvn clean package -DskipTests`, `docker compose up --build` (with `-d`),
`./scenarios/demo.sh`, `./scenarios/heal-check.sh`, `mvn verify`. Only the
Colima variables the README gives were added. The demo was run without a
browser, so the S14 rollback was approved with the curl line `demo.sh` prints
(`POST /api/approvals/3/approve`), which the README also documents. Docker had
the base images cached from earlier runs, so the build time is not a cold pull.

| ID | Test | Req | Expected | Observed | Status |
|---|---|---|---|---|---|
| QA-INF-57 | Build from a fresh clone | NFR | `mvn clean package -DskipTests` passes with only the README prerequisites | Passed in 39s, clone took 1s | Pass |
| QA-INF-58 | `docker compose up --build` from the fresh clone | FR1 | All 12 containers start; the healer answers on :9000 | All 12 up (the 6 with a healthcheck all healthy) after 112s, healer answering at 160s | Pass |
| QA-INF-59 | `demo.sh`, S01 crash | FR2, FR7, FR9 | Incident opens, RESTART at L0, RESOLVED, audit trail printed | Incident after 24s, closed 17s later (41s from the crash), RESOLVED, 8 audit events | Pass |
| QA-INF-60 | `demo.sh`, S14 bad deploy | FR5, FR8, FR9 | HighErrorRate incident, ROLLBACK waits for approval, after approval order-service is back on `1.0` and RESOLVED | Incident after 108s, ROLLBACK waiting at once (risk 49), approved, container on `strata/order-service:1.0`, RESOLVED. Whole demo 613s, of which 457s was waiting for the approval, so about 2.6 min of machine time | Pass |
| QA-INF-61 | `heal-check.sh` right after `demo.sh` | FR2, FR9 | PASSED line | Exit 1 after "crashing order-service", no FAILED message, no reason printed (D-6) | Fail |
| QA-INF-62 | `heal-check.sh` on a settled stack (no alerts firing, cooldown over) | FR2, FR9 | PASSED line | Incident after 22s, RESTART at L0_AUTO, RESOLVED after 34s, audit chain valid; 40s in all | Pass |
| QA-INF-63 | `mvn verify` from the fresh clone (stack stopped) | NFR | Same counts as the README Testing section | 434 unit tests (388 healer, 23 chaos-kit, 15 order-service, 8 inventory-service) and 8 integration tests, 0 failures, 66s. Matches the README | Pass |

So the README works as written for a new person: build, start, both use cases and
the tests, with nothing missing. Two small notes. The Postgres volume is named after
the folder (`strata_...`), so a clone in a folder also called `strata` reuses an older
checkout's database; here the incident numbers started at 5, not 1. That doesn't
happen on a machine that never ran the project. And QA-INF-61, see D-6 below.

### CI

| ID | Test | Req | Expected | Observed | Status |
|---|---|---|---|---|---|
| QA-INF-25 | `mvn -B verify` locally | all | All tests pass | 315 unit tests in strata-healer, 23 + 23 in the two target services, 8 ITs; 0 failures; 58.6s | Pass |
| QA-INF-26 | Coverage summary script | NFR (tests) | Table per module plus total | Total line 94.9%, branch 86.4% (table below) | Pass |
| QA-INF-27 | Infra job checks (promtool, amtool, `docker compose config -q`) | FR2 | All pass | All pass locally; same steps green on main in CI | Pass |
| QA-INF-28 | Test results summary script (#87) | NFR (tests) | Table per module and kind, failing tests listed, exit 1 on failure | 376 tests (322 unit + 8 IT in strata-healer, 23 + 23 in the target services), 0 failed. A fake report with 1 failure and 1 error listed both by name and exited 1 | Pass |
| QA-INF-32 | Loki, Promtail and blackbox config checks (`-verify-config`, `-check-syntax`, `--config.check`), added to the infra job | FR3, FR1 | Our 3 configs pass. A broken copy of each fails: Loki schema `v99`, an unknown key in a Promtail scrape config, `timout` in a blackbox module | All 3 pass. All 3 broken copies exit 1 with the bad line named | Pass |
| QA-INF-33 | Grafana dashboard check (`.github/scripts/check_grafana_dashboards.py`) plus `promtool check rules` on the dashboard's Prometheus queries | FR12 | main's dashboard passes. A broken copy fails on a repeated panel id, an unknown datasource uid, bad PromQL and a file that is not JSON | main: 6 panels, 6 queries parsed, pass. All 4 broken cases reported. The #64 dashboard (open PR, 13 panels, 17 queries) also passes | Pass |
| QA-INF-47 | Alerts, runbook and healer rules agree (`.github/scripts/check_alert_runbook.py`), added to the infra job | FR2, FR3 | Every alert has a severity, summary and description and a runbook section with the same severity. Every healer rule matches a real alert and is in the runbook. A broken copy fails for: an alert renamed in alerts.yml only, a runbook severity changed, a new healer rule for HighMemory, a missing summary, a renamed rule id | main: 5 alerts, 4 healer rules, pass. All 5 broken copies exit 1 and name the problem (the new HighMemory rule also trips the runbook's "there is no rule for HighMemory") | Pass |
| QA-INF-48 | Every alert routes to the healer (`amtool config routes test --verify.receivers=strata-healer`), added to the infra job | FR2 | All 5 alert names resolve to the `strata-healer` receiver. Asking for a receiver that doesn't exist fails | All 5 print `strata-healer`, exit 0. With `--verify.receivers=nobody` it exits 1 | Pass |
| QA-INF-55 | Promtail pipeline check (`.github/scripts/check_promtail_pipeline.py`), added to the infra job. Runs the real `pipeline_stages` from `promtail.yml` with `promtail --stdin --dry-run` on 11 sample lines | FR3 | JSON lines from the target services and plain lines from the healer get the right `level`. Banner and stack trace lines, and lines from other services, get none. No line is changed | With the #102 fix: 11 of 11, 15 runs in a row, about 1.4s per run. Old config: 8 of 11, the 3 healer lines had no level (D-5) | Pass |

## Defects

| ID | Found by | Problem | Status |
|---|---|---|---|
| D-1 | QA-INF-23 | docker-proxy let every method through under `/containers` and `/networks`, because `CONTAINERS=1`, `NETWORKS=1` and `POST=1` switch whole sections on. So `POST /containers/{id}/exec` created an exec (it couldn't be started, `EXEC=0`), and `PUT /containers/{id}/archive` (write files into a container), `/update`, `/kill`, `POST /containers/prune` and network create/delete also reached Docker. | Fixed in #89: our own HAProxy template (`infra/docker-proxy/haproxy.cfg.template`) allows only the healer's calls. Covered by QA-INF-23 and QA-INF-29 to QA-INF-31, and the check runs in the CI infra job. |
| D-2 | Live run (#75) | The first restart in almost every incident failed with `NoHttpResponseException`: the proxy closes idle keep-alive connections after 10s and the pooled client reused a dead one. | Fixed in #75 (`FreshConnectionDockerHttpClient`), covered by QA-INF-15 and QA-INF-24. |
| D-3 | Live run (#40) | HighMemory at 80% never fired: the JVM hit OutOfMemoryError at about 80% heap with the `/chaos/memory` leak. | Fixed in #40, threshold now 50%, covered by QA-INF-07. |
| D-4 | QA-INF-11 | `PrometheusClient` used `Double.parseDouble` on sample values. Java reads `NaN` but not Prometheus's `+Inf` / `-Inf`, and a missing or bad value threw `NumberFormatException`. The verifier only catches `PrometheusException`, so one bad sample would escape the recovery check instead of counting as "not recovered yet". | Fixed: `+Inf`/`-Inf` parsed, bad values wrapped in `PrometheusException`. Covered by QA-INF-11. |
| D-5 | QA-INF-56 | Promtail set no `level` label on the healer's logs. The pipeline used a JSON stage for the healer too, but the healer logs Spring Boot's plain text format, not JSON, so `{service="strata-healer", level="ERROR"}` never matched anything. | Fixed in #102: a regex stage reads the level from the healer's plain format. Covered by QA-INF-55 in CI and QA-INF-56 live. |
| D-6 | QA-INF-61 | `heal-check.sh` stops with exit 1 and no message when run right after S14. After the rollback, order-service is a container the healer made, so `docker compose up -d` in the script makes a new one. The two "ready" checks pass at once on old data (Prometheus still has `up=1` from before), the crash call to `:8080` then hits a service that is still starting, `inject.sh` fails, and `set -e` ends the script with its output thrown away (`>/dev/null 2>&1`). Seen once; the next run on a settled stack passed (QA-INF-62). | Open, reported in #48. `scenarios/` is not in my area. Possible fix: `./scenarios/inject.sh crash order-service >/dev/null 2>&1 \|\| fail "the crash call failed"`, and wait for order-service's own health through the gateway before crashing. For the demo: run `heal-check.sh` before `demo.sh`, or wait about a minute after S14. |

Known limitation, not a test failure: the proxy has to allow `POST /containers/create`
and start for scale out and rollback. It can't check what is inside the create
request, so in theory a compromised healer could create a privileged container.
We did not try this live. The healer only creates copies of existing service
containers (#70).

## Coverage

From JaCoCo on the same run (`python3 .github/scripts/coverage_summary.py .`):

| Module | Line | Branch |
|---|---|---|
| strata-healer | 95.6% | 84.5% |
| inventory-service | 91.7% | 98.1% |
| order-service | 90.7% | 94.0% |
| **Total** | **94.9%** | **86.4%** |

Classes in this area:

| Class | Lines | Branches |
|---|---|---|
| PrometheusRecoveryVerifier | 52/52 | 32/32 |
| PrometheusClient | 35/35 | 13/13 |
| FreshConnectionDockerHttpClient | 8/8 | 2/2 |
| VerificationConfig, PrometheusException, Sample | 10/10 | none |

`PrometheusClient` had the weakest branch coverage (6 of 10). The missed branches
were odd responses from Prometheus: an empty body, and a non-success status
with no `error` field. Tests for these now cover every branch (13 of 13 after the
D-4 fix added a few). Writing them also found D-4.

## Summary

67 of 68 checks pass now. The one failure is QA-INF-61 (D-6, open, in a script outside this area). On the first run (2026-11-27) 26 of 27 passed. The alerts fire at the thresholds and times we designed
and stay quiet while a service or the gateway is still starting. The verifier only
reports recovery after 3 healthy checks in a row. On the live stack a crashed
service went from `docker stop` to verified recovery in about 36s. The one failure
(D-1) was a proxy rule that was looser than we wrote down. It couldn't run a
command, and it was fixed in #89. The edge-case alert tests (QA-INF-34 to
QA-INF-41) found no bug, but they showed that ServiceDown clears after 10 minutes
down (QA-INF-36). On the live stack every alert went from pending to firing in
exactly its `for:` time and reached Alertmanager right away (QA-INF-43 to QA-INF-46).

QA-INF-49 to QA-INF-54 showed that Alertmanager sends the healer one alert per
service, a resolved call within 30s, and a repeat after 5m30s (not 5m) while an
alert stays firing.

QA-INF-55 and QA-INF-56 found D-5: healer logs in Loki had no `level` label. The
config check (QA-INF-32) passed the whole time, because the config was valid. It just
didn't do what we meant for one service.

QA-INF-47 and QA-INF-48 found no bug on main. They are there
because the alert names are written in three files owned by different people, and
a rename in one used to pass CI while the healer silently stopped acting on it.

QA-INF-57 to QA-INF-63 were a fresh clone of main two days before the final demo.
The README worked unchanged: build, `compose up`, both use cases and `mvn verify`
in about 7 minutes of machine time. It found D-6, a silent exit in `heal-check.sh`
when it runs right after S14.

QA-INF-64 to QA-INF-68 used the benchmark's three modes as repeat runs of the
alerts. Detection was the same in every mode within a few seconds for
ServiceDown, HighLatency and HighMemory, so the benchmark's MTTR differences
come from the healer. Three single runs were 30-40s slower than the others
(S16, S17, S18); one run per mode is not enough to say why.

Limits: alert timing depends on the 5s scrape interval, so live numbers vary by a
few seconds between runs. The live checks above were run once; repeated runs are
in the benchmark (#46), and QA-INF-64 to QA-INF-68 compare them.
