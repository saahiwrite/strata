#!/usr/bin/env bash
# Checks docker-proxy's allow list (#63, #89). Starts only the proxy from
# docker-compose.yml and sends calls to it from a curl container on the
# docker-api network, the same way the healer reaches it.
#
# Every call uses a container or network name that does not exist, so nothing
# is changed. An allowed call reaches Docker and gets Docker's answer (200, 400
# or 404). A blocked call gets 403 from the proxy.
#
# Usage: .github/scripts/check_docker_proxy.sh   (from the repo root)
set -euo pipefail

docker compose up -d --wait docker-proxy >/dev/null 2>&1
trap 'docker compose rm -sf docker-proxy >/dev/null 2>&1' EXIT

# "METHOD PATH EXPECT", EXPECT is "allow" (anything but 403) or "deny" (403).
checks='
GET    /_ping                                 allow
GET    /v1.43/version                         allow
GET    /v1.43/containers/json                 allow
GET    /v1.43/containers/strata-no-such/json  allow
POST   /v1.43/containers/create               allow
POST   /v1.43/containers/strata-no-such/start   allow
POST   /v1.43/containers/strata-no-such/stop    allow
POST   /v1.43/containers/strata-no-such/restart allow
DELETE /v1.43/containers/strata-no-such       allow
POST   /v1.43/networks/strata-no-such/connect    allow
POST   /v1.43/networks/strata-no-such/disconnect allow
POST   /v1.43/containers/strata-no-such/exec    deny
PUT    /v1.43/containers/strata-no-such/archive deny
GET    /v1.43/containers/strata-no-such/archive deny
GET    /v1.43/containers/strata-no-such/export  deny
GET    /v1.43/containers/strata-no-such/logs    deny
POST   /v1.43/containers/strata-no-such/update  deny
POST   /v1.43/containers/strata-no-such/kill    deny
POST   /v1.43/containers/strata-no-such/pause   deny
POST   /v1.43/containers/strata-no-such/rename  deny
POST   /v1.43/containers/strata-no-such/attach  deny
POST   /v1.43/containers/prune                deny
POST   /v1.43/networks/create                 deny
POST   /v1.43/networks/prune                  deny
DELETE /v1.43/networks/strata-no-such         deny
DELETE /v1.43/containers/strata-no-such/exec  deny
POST   /v1.43/exec/strata-no-such/start       deny
GET    /v1.43/images/json                     deny
GET    /v1.43/info                            deny
GET    /v1.43/volumes                         deny
POST   /v1.43/build                           deny
'

script='fail=0
while read -r method path expect; do
  [ -z "$method" ] && continue
  code=$(curl -s -o /dev/null -w "%{http_code}" -X "$method" \
    -H "Content-Type: application/json" -d "{}" "http://docker-proxy:2375$path")
  if [ "$expect" = deny ]; then ok=$([ "$code" = 403 ] && echo y || echo n)
  else ok=$([ "$code" != 403 ] && [ "$code" != 000 ] && echo y || echo n); fi
  if [ "$ok" = y ]; then r=ok; else r=FAIL; fail=1; fi
  printf "%-4s %-6s %-45s %-5s got %s\n" "$r" "$method" "$path" "$expect" "$code"
done
exit $fail'

echo "$checks" | docker run --rm -i --network strata_docker-api \
  curlimages/curl:8.11.1 sh -c "$script"
