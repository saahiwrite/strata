#!/usr/bin/env bash
#
# heal-check.sh: the primary use case on the real Docker Compose stack, end to end.
#
# Starts the stack (unless --no-up), crashes order-service through its failure switch
# (S01), and waits for STRATA to restart it on its own: an incident must open, end
# RESOLVED, the container must be running again and the audit chain must still verify.
# Exits 0 on success and prints how long each step took; on failure it prints why and
# the healer's last log lines. CI runs it on every push and pull request.
#
# Usage:
#   mvn -B package -DskipTests          # the images copy the built jars
#   cp .env.example .env                # once
#   ./scenarios/heal-check.sh           # docker compose up -d --build, then the check
#   ./scenarios/heal-check.sh --no-up   # the stack is already running
#
# Environment: HEALER_URL (default http://localhost:9000), PROMETHEUS_URL
# (default http://localhost:9090), HEAL_TIMEOUT seconds (default 180).
# Run it again only after the healer's 60 s cooldown for the container has passed;
# a second crash inside it is handed to a human by design (S04).

set -euo pipefail

cd "$(dirname "$0")/.."

HEALER="${HEALER_URL:-http://localhost:9000}"
PROMETHEUS="${PROMETHEUS_URL:-http://localhost:9090}"
TIMEOUT="${HEAL_TIMEOUT:-180}"
CONTAINER=strata-order-service-1

log() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }

fail() {
    log "FAILED: $*"
    echo "--- last healer log lines ---"
    docker compose logs --tail 60 strata-healer 2>/dev/null || true
    exit 1
}

# Prints one field of a JSON document read from stdin, e.g. json '[0]["status"]'
json() {
    python3 -c "import json,sys
try:
    d=json.load(sys.stdin); print(eval('d'+sys.argv[1]))
except Exception:
    print('')" "$1"
}

# Waits until "$@" succeeds, at most $1 seconds
wait_for() {
    local seconds=$1 what=$2
    shift 2
    local deadline=$((SECONDS + seconds))
    until "$@" >/dev/null 2>&1; do
        [ "$SECONDS" -lt "$deadline" ] || fail "$what (waited ${seconds}s)"
        sleep 2
    done
}

healer_up() { curl -sf "$HEALER/actuator/health" | grep -q '"UP"'; }

# ServiceDown only fires for a service Prometheus has seen up, so wait for a scrape
order_service_scraped() {
    curl -sf "$PROMETHEUS/api/v1/query" --data-urlencode 'query=up{job="order-service"}' \
        | json '["data"]["result"][0]["value"][1]' | grep -qx 1
}

running() { [ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null)" = true ]; }

latest_incident() { curl -sf "$HEALER/api/incidents" | json "$1"; }

if [ "${1:-}" != "--no-up" ]; then
    [ -f .env ] || fail "no .env (run: cp .env.example .env)"
    ls strata-healer/target/strata-healer.jar >/dev/null 2>&1 || fail "no healer jar (run: mvn -B package -DskipTests)"
    log "starting the stack: docker compose up -d --build"
    docker compose up -d --build --quiet-pull >/dev/null 2>&1 || fail "docker compose up failed"
fi

log "waiting for the healer and for Prometheus to see order-service"
wait_for 180 "the healer did not become healthy" healer_up
wait_for 120 "Prometheus never scraped order-service" order_service_scraped
running || fail "$CONTAINER is not running before the test"

before=$(latest_incident '[0]["id"]')
log "crashing order-service (S01)"
start=$SECONDS
./scenarios/inject.sh crash order-service >/dev/null 2>&1
wait_for 30 "$CONTAINER did not stop after the crash switch" sh -c "! docker inspect -f '{{.State.Running}}' $CONTAINER | grep -q true"
log "order-service is down"

new_incident() { id=$(latest_incident '[0]["id"]'); [ -n "$id" ] && [ "$id" != "$before" ]; }
wait_for "$TIMEOUT" "no incident opened" new_incident
detected=$((SECONDS - start))
id=$(latest_incident '[0]["id"]')
log "incident $id opened after ${detected}s"

closed() { [ "$(latest_incident '[0]["status"]')" != OPEN ]; }
wait_for "$TIMEOUT" "incident $id is still open" closed
status=$(latest_incident '[0]["status"]')
total=$((SECONDS - start))
[ "$status" = RESOLVED ] || fail "incident $id ended $status, not RESOLVED"
running || fail "incident $id is RESOLVED but $CONTAINER is not running"
log "incident $id RESOLVED after ${total}s; $CONTAINER is running again"

action=$(curl -sf "$HEALER/api/incidents/$id" | json '["decisions"][0]["action"]')
level=$(curl -sf "$HEALER/api/incidents/$id" | json '["decisions"][0]["autonomyLevel"]')
[ "$action" = RESTART ] || fail "expected a RESTART decision, got '$action'"
valid=$(curl -sf "$HEALER/api/audit/verify" | json '["valid"]')
[ "$valid" = True ] || fail "the audit chain does not verify"

log "PASSED: crash -> incident in ${detected}s -> $action at $level -> RESOLVED in ${total}s, audit chain valid"
