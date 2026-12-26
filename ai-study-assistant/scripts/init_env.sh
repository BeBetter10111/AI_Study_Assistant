#!/bin/sh
# Add the secrets docker-compose.yml needs to .env. Values that are already there are kept.
set -eu
FILE="${1:-$(dirname "$0")/../.env}"
touch "$FILE"

secret() { od -An -N32 -tx1 /dev/urandom | tr -d ' \n'; }

# The file may not end with a newline.
[ -z "$(tail -c1 "$FILE")" ] || echo >> "$FILE"
added=""
for name in JWT_SECRET IDENTITY_TOKEN STUDY_TOKEN LEARNING_TOKEN INDEX_SERVICE_TOKEN JUDGE_TOKEN EVENTS_SIGNING_KEY \
    IDENTITY_DB_PASSWORD STUDY_DB_PASSWORD LEARNING_DB_PASSWORD PRACTICE_DB_PASSWORD INDEX_DB_PASSWORD \
    STUDY_MINIO_SECRET LEARNING_MINIO_SECRET INDEX_MINIO_SECRET; do
  if ! grep -qE "^$name=[^[:space:]]" "$FILE"; then
    grep -vE "^$name=" "$FILE" > "$FILE.tmp" || true      # an empty value would hide the new one
    echo "$name=$(secret)" >> "$FILE.tmp"
    cat "$FILE.tmp" > "$FILE" && rm "$FILE.tmp"
    added="$added $name"
  fi
done
echo "Added to $FILE:${added:- nothing, all secrets are there}"
