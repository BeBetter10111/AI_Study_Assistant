#!/usr/bin/env bash
# Are the gateway and every service behind it alive? Needs no account and changes nothing.
#
#   BASE_URL=http://localhost:8000 scripts/smoke_test.sh
set -euo pipefail
BASE_URL="${BASE_URL:-http://localhost:8000}"
RETRIES="${RETRIES:-20}"

status() { curl --silent --output /dev/null --write-out "%{http_code}" --max-time 10 "$@" || true; }

for path in /health /health/identity /health/study /health/learning /health/practice; do
  for attempt in $(seq "$RETRIES"); do
    code="$(status "$BASE_URL$path")"
    [ "$code" != 200 ] || break
    [ "$attempt" -lt "$RETRIES" ] || { echo "FAILED: $path answers $code"; exit 1; }
    sleep 3
  done
  echo "ok   $path"
done

expect() {      # expect <status> <what it shows> <curl arguments>
  local wanted="$1" what="$2" code
  shift 2
  code="$(status "$@")"
  [ "$code" = "$wanted" ] || { echo "FAILED: $what: $code instead of $wanted"; exit 1; }
  echo "ok   $what"
}
json=(-H "Content-Type: application/json")
expect 401 "identity reads its database" "${json[@]}" -d '{"identifier":"smoke-test","password":"does-not-matter"}' "$BASE_URL/api/auth/login"
# A made-up token: each service has to ask identity about it. 503 would mean that it cannot.
for path in /api/documents /api/kids/rewards /api/practice/problems; do
  expect 401 "$path asks identity" -H "Authorization: Bearer made-up" "$BASE_URL$path"
done
expect 404 "private routes are not public" -X POST "$BASE_URL/internal/v1/principal"
echo "SMOKE TEST PASSED"
