#!/usr/bin/env bash
# Minimal post-deployment smoke test — check for obvious failures before
# trusting a new release. Used in the CD pipeline (deploy-staging/production) and
# when run manually after `docker compose up -d` locally.
#
# Usage: BASE_URL=http://localhost:8000 ./scripts/smoke_test.sh
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8000}"
MAX_RETRIES="${MAX_RETRIES:-10}"
RETRY_DELAY_S="${RETRY_DELAY_S:-3}"

log() { echo "[smoke_test] $*"; }

# 1) Wait for /health to return 200 — retry because a newly started container may need a few seconds
#    for the backend to connect to Postgres/Qdrant/MinIO (see app/main.py).
log "Waiting for $BASE_URL/health to be ready..."
attempt=1
until curl --silent --fail --max-time 5 "$BASE_URL/health" > /tmp/health_response.json; do
  if [ "$attempt" -ge "$MAX_RETRIES" ]; then
    log "FAILED: /health did not return 200 after $MAX_RETRIES attempts."
    exit 1
  fi
  log "Attempt $attempt/$MAX_RETRIES: not ready yet, retrying in ${RETRY_DELAY_S}s..."
  attempt=$((attempt + 1))
  sleep "$RETRY_DELAY_S"
done
log "OK: /health = $(cat /tmp/health_response.json)"

# 2) Call one or two important APIs — they do not need to return "correct" data;
#    the goal is only to verify that the server does not crash or return 504/502 for a minimally valid payload.
log "Checking that /api/chat/query responds (no context required)..."
chat_status=$(curl --silent --output /dev/null --write-out "%{http_code}" --max-time 10 \
  -X POST "$BASE_URL/api/chat/query" \
  -H "Content-Type: application/json" \
  -d '{"question": "smoke test ping"}')

if [ "$chat_status" != "200" ]; then
  log "FAILED: /api/chat/query returned HTTP $chat_status (expected 200)."
  exit 1
fi
log "OK: /api/chat/query returned HTTP 200."

log "Checking that /api/auth/login returns a valid error for a nonexistent account (not 500)..."
auth_status=$(curl --silent --output /dev/null --write-out "%{http_code}" --max-time 10 \
  -X POST "$BASE_URL/api/auth/login" \
  -H "Content-Type: application/json" \
  -d '{"email": "smoke-test@example.com", "password": "does-not-matter"}')

if [ "$auth_status" != "401" ]; then
  log "FAILED: /api/auth/login returned HTTP $auth_status (expected 401, not 500)."
  exit 1
fi
log "OK: /api/auth/login returned HTTP 401 as expected (no crash)."

log "SMOKE TEST PASS — the deployment looks alive and responds correctly."
