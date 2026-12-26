#!/bin/sh
# Run on the server, in the folder with docker-compose.yml and .env.
#
#   sh scripts/deploy.sh <image tag> [image prefix]     # for example  4f1c...  ghcr.io/owner/repo/
#   sh scripts/deploy.sh --rollback                     # the version before the last deploy
#
# The tag is kept in .env (IMAGE_TAG), so a later `docker compose up -d` starts the same version. A version that does
# not start, or whose sandbox leaks, is replaced by the one before.
set -eu
cd "$(dirname "$0")/.."
export COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.yml:docker-compose.prod.yml}"

value() { sed -n "s|^$1=||p" .env | tail -1; }
set_value() {
  grep -v "^$1=" .env > .env.tmp || true
  echo "$1=$2" >> .env.tmp
  cat .env.tmp > .env && rm .env.tmp
}
start() {
  docker compose pull --quiet &&
    docker compose up -d --no-build --wait --wait-timeout 600 &&
    docker compose exec -T judge python -m judge.selftest
}
back() {
  previous="$(value IMAGE_TAG_PREVIOUS)"
  [ -n "$previous" ] || { echo "There is no version to go back to." >&2; exit 1; }
  echo "Back to $previous"
  set_value IMAGE_TAG "$previous"
  start
}

if [ "${1:?image tag or --rollback}" = "--rollback" ]; then
  back
  exit
fi

sh scripts/init_env.sh
current="$(value IMAGE_TAG)"
[ "$current" = "$1" ] || set_value IMAGE_TAG_PREVIOUS "$current"
set_value IMAGE_TAG "$1"
# Image names are lower case, whatever the repository is called.
[ -z "${2:-}" ] || set_value IMAGE_PREFIX "$(echo "$2" | tr '[:upper:]' '[:lower:]')"
if ! start; then
  echo "Version $1 did not start." >&2
  back
  exit 1
fi
docker image prune -f > /dev/null
echo "Running: $1"
