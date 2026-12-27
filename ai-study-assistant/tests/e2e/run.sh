#!/bin/sh
# The whole system in Docker, on its own ports and volumes, with a fake LLM.
#
#   sh tests/e2e/run.sh            # build, start, test, remove
#   KEEP=1 sh tests/e2e/run.sh     # leave it running afterwards
#
# Needs: pip install pytest httpx websockets
set -eu
cd "$(dirname "$0")/../.."
ENV_FILE="${E2E_ENV_FILE:-tests/e2e/.env.e2e}"
if [ ! -f "$ENV_FILE" ]; then
  cat > "$ENV_FILE" <<'VALUES'
APP_ENV=development
GATEWAY_PORT=18000
FRONTEND_PORT=15173
POSTGRES_PORT=15432
REDIS_PORT=16379
QDRANT_PORT=16333
MINIO_PORT=19000
MINIO_CONSOLE_PORT=19001
INGEST_WORKER_CONCURRENCY=1
PRACTICE_WORKER_CONCURRENCY=1
OLLAMA_BASE_URL=http://fake-llm:11434
VALUES
  sh scripts/init_env.sh "$ENV_FILE"
fi
export E2E_COMPOSE="docker compose -p asa-e2e --env-file $ENV_FILE -f docker-compose.yml -f tests/e2e/docker-compose.e2e.yml"
[ -n "${KEEP:-}" ] || trap '$E2E_COMPOSE --profile tools down -v' EXIT

$E2E_COMPOSE up -d --build --wait --wait-timeout 900 gateway identity study study-worker learning practice \
  practice-worker document-index document-index-worker judge fake-llm fake-smtp
${PYTHON:-python} -m pytest -q -p no:cacheprovider tests/e2e "$@"
