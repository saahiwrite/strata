# Benchmark: partial run, S01-S12, full STRATA (#46)

Two sets of results: three repeated runs on 2026-12-02 (averages and spread), and the first single run on 2026-11-26. Both cover the 12 scenarios that `inject.sh` can run today (S01-S12 in `scenarios/README.md`), with **full STRATA** only. The rules-only and no-healer modes need a mode switch in the healer (see "Not done yet" below).

- Date: 2026-11-26, on `main` at `4b4991f` (after #75)
- Machine: MacBook, Colima VM with 2 CPUs and 3 GB RAM, the Compose stack from a clean start (`docker compose down -v` first)
- LLM diagnosis: off (the `llm` profile was not started), so alerts with no matching rule go straight to a human
- Raw data: [`results.csv`](results.csv), one row per incident

## How to run it

```bash
docker compose up -d --build        # stack running, as in the README
python3 scenarios/benchmark.py      # S01-S12, about 35 minutes
python3 scenarios/benchmark.py S01 S08   # or just some scenarios
```

For each scenario the script puts the stack back to normal (switches off, extra replicas removed, no alerts, healer cooldown over), injects it with `inject.sh`, and watches `/api/incidents` until every incident is closed. While it runs it sends about 4 requests a second to each service through Nginx, like real users. Without that, the scenarios that send one burst of requests finish before Prometheus sees the error counter twice, and no error-rate alert can fire.

**Detect** is the time from injection to the incident opening. **Close** is the time from injection to the incident closing (RESOLVED after the verifier saw 3 healthy checks, or ESCALATED to a human).

## Repeated runs: 3 x S01-S12 (2026-12-02)

Three full runs on `main` at `e5ef153` (after the proxy allow list, #90), same machine and settings as below. Each run started from a clean stack (`docker compose down -v`, then `up -d --build`). Raw data: [`repeats/run1.csv`](repeats/run1.csv), [`run2.csv`](repeats/run2.csv), [`run3.csv`](repeats/run3.csv). The tables come from:

```bash
python3 scenarios/benchmark_summary.py docs/benchmark/repeats/run*.csv
```

Close is when the scenario's last incident closed.

| Scenario | Final status, runs 1-3 | Resolved | Detect, mean (min-max) | Close, mean (min-max) |
|---|---|---|---|---|
| S01 order-service crash | RESOLVED x3 | 3/3 | 15s (14-15) | 29s (28-32) |
| S02 inventory-service crash | RESOLVED x3 | 3/3 | 13s (11-17) | 28s (25-32) |
| S03 both crash | RESOLVED x3 | 3/3 | 14s (12-15) | 35s (31-40) |
| S04 crash loop | ESCALATED x3 | 0/3 | 16s (15-16) | 82s (80-86) |
| S05 100% errors | ESCALATED x3 | 0/3 | 39s (38-39) | 44s (44-45) |
| S06 30% errors | NO_INCIDENT x3 (benchmark bug, see below) | 0/3 | - | - |
| S07 2% errors (noise) | NO_INCIDENT x3 (correct) | - | - | - |
| S08 order-service slow | RESOLVED x3 | 3/3 | 38s (37-39) | 50s (47-54) |
| S09 inventory-service slow | RESOLVED x3 | 3/3 | 40s (37-44) | 50s (47-54) |
| S10 slow and failing | ESCALATED x3 | 0/3 | 35s (33-38) | 129s (127-133) |
| S11 memory to OOM | RESOLVED x3 | 3/3 | 29s | 47s (45-49) |
| S12 memory grows | ESCALATED x3 | 0/3 | 52s (50-56) | 57s (55-61) |

| Measure | Mean over 3 runs (min-max) | Per run |
|---|---|---|
| Auto-resolution rate | 55% | 6/11, 6/11, 6/11 |
| MTTR, injection to RESOLVED | 40s (38-43) | 43s, 38s, 38s |
| Mean time to detect | 33s (33-34) | 34s, 33s, 33s |
| False alarms (S07) | 0 | 0, 0, 0 |
| False fixes (verifier said not recovered) | 1 (S10 scale out) | 1, 1, 1 |
| Incidents | 13 | 13, 13, 13 |

What the repeats show:

- **The results are stable.** Every scenario ended the same way in all 3 runs. Times moved by at most 9s between runs (S10 close moved 6s, S03 close 9s).
- **MTTR is 40s, down from 48s on 2026-11-26.** The crash scenarios close faster: S01 29s (was 38s), S03 35s (was 40s), S11 47s (was 69s). Almost all of the time is detection (`ServiceDown` waits 10s) and Spring Boot starting again.
- **The new proxy rules (#90) didn't break any action.** Every restart and scale out went through `docker-proxy`. No action failed on a 403.
- **S06 was a benchmark bug, now fixed.** S06 sends 300 requests in one fast burst. While the burst is inside `HighErrorRate`'s 1m window, Prometheus measured only about 17-22% errors: the 5xx counter only exists after the first error, and `rate()` can't count the errors from before that counter's first scrape. After the burst, steady traffic shows the real ~28% and the alert fires, but only about a minute after injection. `benchmark.py` gave up after 45s with nothing pending, so it recorded NO_INCIDENT. `QUIET_AFTER_S` is now 95s (1m window + 30s `for:`). With the fix, S02 then S06 three times in a row gave `HighErrorRate` and ESCALATED every time, detect 39s, 74s and 92s, and S07 still gave no incident ([`repeats/s06-after-fix.csv`](repeats/s06-after-fix.csv)). So S06 is detected, but slowly and with a big spread, because 30% is close to the 20% limit.

## First run (2026-11-26)


| Scenario | What we injected | Incidents | Action | Final status | Detect | Close |
|---|---|---|---|---|---|---|
| S01 | order-service crashes | 1 | RESTART (L0) | RESOLVED | 13s | 38s |
| S02 | inventory-service crashes | 1 | RESTART (L0) | RESOLVED | 20s | 35s |
| S03 | both crash at once | 2 | RESTART x2 (L0) | RESOLVED | 14s | 40s |
| S04 | order-service crash loop (3 crashes, 60s apart) | 2 | RESTART, then cooldown | ESCALATED | 14s | 79s |
| S05 | order-service fails every request | 1 | none (no rule) | ESCALATED | 40s | 45s |
| S06 | inventory-service fails 30% | 0 | - | no incident (see notes) | - | - |
| S07 | order-service fails 2% (noise) | 0 | - | no incident (correct) | - | - |
| S08 | order-service 2s slow | 1 | SCALE_OUT (L0) | RESOLVED | 39s | 49s |
| S09 | inventory-service 5s slow | 1 | SCALE_OUT (L0) | RESOLVED | 42s | 59s |
| S10 | order-service slow and failing 50% | 2 | SCALE_OUT, then none | ESCALATED | 33s | 146s |
| S11 | order-service memory grows until OOM | 1 | RESTART (L0) | RESOLVED | 34s | 69s |
| S12 | inventory-service memory grows | 1 | none (no rule) | ESCALATED | 55s | 62s |

| Measure | Value |
|---|---|
| Auto-resolution rate (fault scenarios that ended RESOLVED with no human) | 6/11 (55%) |
| MTTR, injection to RESOLVED, auto-resolved scenarios | 48s |
| Mean time to detect | 34s |
| False alarms (S07, where no incident is right) | 0 |
| False fixes (action ran, verifier said not recovered) | 1 (S10 scale out) |
| Approvals asked | 0 of 13 incidents (no L2 action in S01-S12) |
| Prompt-injection block rate | not measured (S15-S16 need #72) |

### What the numbers say

- **Crashes heal on their own.** S01-S03 and S11 ended RESOLVED in 35-69s with no human. About 15s of that is detection (`ServiceDown` waits 10s), and most of the rest is Spring Boot starting again.
- **The cooldown does its job in S04.** The first crash was restarted. The second came 60s later, while the cooldown was still on, so STRATA stopped and handed it to a human instead of restarting in a loop.
- **Slow responses are fixed by scaling out.** S08 and S09 ended RESOLVED in about 50-60s.
- **Error-rate and memory alerts go to a human.** S05, S10 (the error part) and S12 were detected but ended ESCALATED, because `rules.yaml` only has a rule for `HighErrorRate` right after a deploy (rollback), and no rule for `HighMemory`. This is the safe default. The catalogue expected a restart for these, so adding restart rules would raise auto-resolution to about 9/11. That's a decision for the healer rules owner (Madhuri).
- **S10 shows a false fix.** STRATA scaled out for the slow responses, but half the requests kept failing, so the verifier said "not recovered" and the incident was escalated. That's the right outcome for a wrong fix. It also means the restart trust record was not touched, only scale out got a failure.
- **No false alarm on noise (S07).** 2% errors stayed below the 20% threshold.

### Notes and problems found

- **S06 missed in the full run but works alone.** In the full run S06 (30% errors) ended with no incident. Run on its own right after (`results-s06-rerun.csv`), `HighErrorRate` fired at 39s and the incident was escalated like S05. A 30% error rate is close to the 20% threshold and the alert needs 30s above it, so the result depends on how quickly the rate builds up. The real cause was the benchmark's 45s watch window, fixed on 2026-12-02 (see the repeated runs above).
- **The benchmark found a real bug.** In the first try (Nov 24), the first restart of almost every incident failed with `NoHttpResponseException: docker-proxy:2375 failed to respond`, and services stayed down about 6 minutes until the alert repeated. Fixed in #75. All numbers here are after the fix.
- Each scenario was run once, so these are single measurements, not averages. See the repeated runs above.

## Not done yet

- **Modes.** "Manual fix" and "rules only (no risk gate)" need a `strata.mode` setting in `HealingOrchestrator`. That code belongs to the orchestrator owner, so it should be agreed with Madhuri first.
- **S13-S18.** They need the Phase 3 injections from #72 (traffic spike, bad deploy, malicious log lines). S18 (Nginx down) works by hand since #74.
