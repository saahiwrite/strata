# Alert runbook

What to do when one of the 5 alerts in `infra/prometheus/alerts.yml` fires.
For each alert: what it means, what STRATA does on its own, how to check by hand,
and what to do when STRATA hands the incident to you (status `ESCALATED` or an
approval waiting).

Every command here was run on the Compose stack on 2026-11-28 (main at `68b2836`).
Ports are the defaults from `.env.example`.

## Where to look first

| What | How |
|------|-----|
| Firing alerts | `curl -s localhost:9093/api/v2/alerts` or http://localhost:9093 |
| Latest incidents | `curl -s localhost:9000/api/incidents` |
| One incident with its decisions and audit trail | `curl -s localhost:9000/api/incidents/<id>` |
| Actions waiting for approval (L2) | `curl -s localhost:9000/api/approvals` |
| Graphs and logs | Grafana http://localhost:3000, dashboard "STRATA target services" |
| Logs of one container | `curl -s -G localhost:3100/loki/api/v1/query_range --data-urlencode 'query={container="strata-order-service-1"}' --data-urlencode since=10m` |
| Audit log still intact | `curl -s localhost:9000/api/audit/verify` (should say `"valid":true`) |

The incident's `audit` list tells you why STRATA did what it did. The
`DIAGNOSIS` entry shows the rule that matched (or `"no diagnosis"`), and
`INCIDENT_CLOSED` gives the reason it closed.

How long things take: Alertmanager waits `group_wait: 5s` before it sends an
alert. While the alert is still firing it sends it again 5m to 5m30s later
(`repeat_interval: 5m`, checked on the 30s `group_interval` ticks; 5m30s
measured in QA-INF-52). A resolved alert reaches the healer within 30s.
The healer won't restart the same container twice within 60s (cooldown).

## ServiceDown (critical)

**Means:** Prometheus could not scrape `/actuator/prometheus` on order-service or
inventory-service for 10s, and the service was up at some point in the last 10
minutes. That usually means it crashed or was killed.

**STRATA does:** rule `out-of-memory-restart` if a recent log line has
`OutOfMemoryError`, else `service-down-restart`. Both restart the container at
L0 (auto). The verifier then waits up to 90s for 3 good checks in a row.

On 2026-11-28 (S01, order-service crash): the alert reached Alertmanager after
22s, the incident opened at 31s, the container restarted at 33s, and the
incident was `RESOLVED` 79s after the crash. Risk score 10, `L0_AUTO`.

**Check by hand:**
```bash
curl -s localhost:9090/api/v1/query --data-urlencode 'query=up{job=~"order-service|inventory-service"}'
docker compose ps order-service inventory-service
```

**If escalated:** this happens when the cooldown blocks a second restart (a
crash loop, scenario S04) or the restart didn't bring the service back in time.
1. Read the crash in the logs (Grafana "Logs" panel, or the Loki query above).
   Look for `OutOfMemoryError`, a failed DB connection, or a bad config.
2. Fix the cause. A restart only helps if the crash was a one-off.
3. `docker compose up -d order-service` (or `inventory-service`).

**False alarms:** a service that is still starting does not fire this alert. That
is what the `max_over_time(...[10m]) == 1` part is for.

**Clears by itself after 10 minutes:** the same guard means that once a service has
been down for more than 10 minutes, the alert goes away and Alertmanager sends
"resolved", even though the service is still down. Don't read that as fixed.
Check `docker compose ps` (tested in `alerts-test.yml`, QA-INF-36).

## HighErrorRate (warning)

**Means:** more than 20% of requests to a service returned 5xx over the last
minute, for 30s. `/actuator/*` and `/chaos/*` calls don't count.

**STRATA does:** rule `error-rate-after-deploy-rollback` only if the logs show
the service just started (`Started OrderServiceApplication` or
`Started InventoryServiceApplication`). Then it proposes a ROLLBACK, which always
needs approval (`minLevel: L2_APPROVAL` in `policy.yaml`). With no recent start in
the logs, no rule matches. The local LLM may propose something (that also needs
approval), otherwise the incident is `ESCALATED`.

In the benchmark (S05, order-service failing every request) no rule matched and
the incident was escalated after 45s. See `docs/benchmark/README.md`.

**Check by hand:**
These return nothing when there was no traffic in the last minute.
```bash
curl -s localhost:9090/api/v1/query --data-urlencode 'query=sum by (service) (rate(http_server_requests_seconds_count{status=~"5..",uri!~"/actuator.*|/chaos.*"}[1m])) / sum by (service) (rate(http_server_requests_seconds_count{uri!~"/actuator.*|/chaos.*"}[1m]))'
```
Then look at which `uri` is failing in the Grafana "Error rate" panel, and at the
stack traces in the logs.

**If an approval is waiting:** `curl -s localhost:9000/api/approvals`, then
`curl -s -X POST localhost:9000/api/approvals/<id>/approve` (or `/deny`). Before
you approve a rollback, check that the errors started with the new image. A
rollback replaces every instance of the service.

**If escalated:** the errors did not come from a new deploy. Check the
dependency it calls (order-service calls inventory-service) and the database.
A restart rarely fixes a steady error rate.

## HighLatency (warning)

**Means:** p95 response time of a service is above 1s over the last minute, for
30s. Needs traffic: with no requests the quantile is NaN and nothing fires.

**STRATA does:** rule `high-latency-scale-out` adds one instance (SCALE_OUT, L0),
up to `strata.scale.max-instances: 3`. The copy joins the service's network, and
Nginx looks up the service name through Docker DNS, so it starts sending traffic
to the copy too.

In the benchmark: S08 (order-service 2s slow) resolved 49s after injection, S09
(inventory-service 5s slow) after 59s.

**Check by hand:**
```bash
curl -s localhost:9090/api/v1/query --data-urlencode 'query=histogram_quantile(0.95, sum by (service, le) (rate(http_server_requests_seconds_bucket{uri!~"/actuator.*|/chaos.*"}[1m])))'
docker ps --filter name=strata-order-service
```

**If escalated:** a scale out only helps when the service is short of capacity.
If every instance is slow (a slow database or a slow downstream call), more
copies won't help. S10 (slow and failing) ended up escalated this way. Find the
slow call in the logs. Remove extra copies when done:
`docker rm -f <copy name>`.

## HighMemory (warning)

**Means:** heap above 50% of max for 15s. Why 50% and not 80%: on this stack the
JVM throws `OutOfMemoryError` at about 80% (see the comment in `alerts.yml`), so
50% leaves time to act. An idle service sits under 10%.

**STRATA does:** there is no rule for HighMemory, so no action. The LLM is asked.
If it proposes nothing, the incident is `ESCALATED`. If the leak keeps going,
the service crashes, ServiceDown fires, and the `out-of-memory-restart` rule
restarts it (scenario S11).

On 2026-11-28 (S12, inventory-service leaking 5 MB/s): incident escalated 69s
after injection with `"no rule matched and no LLM diagnosis"`. Heap was at 75%.

**Check by hand:**
```bash
curl -s localhost:9090/api/v1/query --data-urlencode 'query=sum by (service) (jvm_memory_used_bytes{area="heap"}) / sum by (service) (jvm_memory_max_bytes{area="heap"} > 0)'
```

**If escalated:** restart before it crashes, then look for the leak.
```bash
docker compose restart inventory-service
```
On 2026-11-28 this took heap from 75% to 5%, and the alert cleared 19s after the
restart. The restart did not set off ServiceDown. The chaos leak lives in memory,
so the restart also ends it. A real leak will come back, so find it in the code.

## GatewayDown (critical)

**Means:** the blackbox exporter got no answer from Nginx `/nginx-health` for
15s, and Nginx was up in the last 10 minutes. Every request to the services goes
through Nginx, so users see nothing at all.

**STRATA does:** opens an incident but never acts. Nginx is not on the allow
list in `policy.yaml`, so this one is always for a human.

**Check by hand:**
```bash
curl -s localhost:9090/api/v1/query --data-urlencode 'query=probe_success{job="gateway"}'
curl -s -o /dev/null -w '%{http_code}\n' localhost:8080/nginx-health
docker compose logs --tail 50 nginx
```

**Fix:** `docker compose up -d nginx`. If it won't start, check
`infra/nginx/nginx.conf` (a bad config stops it at startup) and that port 8080 is
free on the host.

## When the healer itself is down

Alertmanager keeps retrying the webhook, but nothing gets healed. Check
`docker compose ps strata-healer` and `docker compose logs --tail 100 strata-healer`.
It needs Postgres to be healthy and docker-proxy to be running. Restarts from the
healer go through docker-proxy, so if every action fails with 403, check the proxy
allow list in `infra/docker-proxy/haproxy.cfg.template` and run
`.github/scripts/check_docker_proxy.sh`. A new kind of action that needs another
Docker call has to be added to that list.
