# Architecture

Each service has its own code, image, database and database login. Services talk over private HTTP APIs and events, never
through each other's tables or code. `libs/asa_common` holds what they share: infrastructure, message formats and pure
functions, no tables.

```
browser ──► gateway :8000 ──► identity | study | learning | practice
                                         │                    │
                                         ▼                    ▼
                                document-index ──► Qdrant   judge (nsjail)
```

| Service | Public paths | Owns |
|---|---|---|
| `gateway` | port 8000; the path decides the service (`gateway/nginx.conf`) | nothing |
| `identity` | `/api/auth`, logins of children and pupils, `/api/admin/school` | accounts, classes; the only holder of `JWT_SECRET` and the SMTP login |
| `study`, `study-worker` | `/api/{documents,chat,conversations,quiz,exams,lecturer,speech}` | documents and their files, chats, quizzes, exam papers |
| `learning` | `/api/kids`, `/api/family`, `/api/teacher`, `/api/school/exams`, rankings | stars, skills, flashcards, class tests and their photos, safety alerts |
| `practice`, `practice-worker` | `/api/practice` and its WebSocket | problems, submissions, levels, badges |
| `document-index`, `document-index-worker` | none | vectors in Qdrant, knowledge graph, index jobs ([details](document-index.md)) |
| `judge` | none | nothing; runs untrusted code without a network |

One Postgres server holds five databases (`asa_identity`, `asa_study`, `asa_learning`, `asa_practice`, `asa_index`). Each
login can open only its own.

## How services work together

**Who is asking.** A service sends the caller's token to identity (`POST /internal/v1/principal`) on every request and gets
back the account: role, grade, family, class. Nothing is cached, so a password change ends old sessions at once. If identity
is down the answer is 503, not 401: the web app keeps the user signed in.

**Private calls.** Each called service has its own bearer token. The gateway answers 404 for `/internal/*`.

| Caller | Called | For |
|---|---|---|
| all | identity | the account behind a token, names |
| learning | identity | classes and pupils, linking a child, time limits |
| study | learning | before a child's chat: is the time used up, is there an exercise to answer with |
| learning | study | a child's recent questions, for the family report |
| practice | study | passages for a hint; study checks the access |
| study | document-index | search, knowledge graph, embeddings |

If learning is down, chat still answers. If study or the index is down, hints come without passages.

**Events.** The sender writes the event in the same transaction as its data (`event_outbox`), then publishes it on a Redis
stream. Every receiver remembers what it handled (`processed_events`), so an event may arrive late or twice.

| Event | From | Effect |
|---|---|---|
| `user.deleted` | identity | study, learning and practice delete what they hold about the user |
| `class.deleted` | identity | learning deletes the tests, answers and photos of the class |
| `child.turn` | study | learning counts the activity and the star |
| `child.safety` | study | learning records the alert; the event has the kind of alert, never the child's words |
| `safety.mail` | learning | identity e-mails the parent about a serious alert |

An event that fails is tried again after 30 seconds, then 1, 2, 4 … minutes, at most one hour apart. After 30 attempts (about
a day) it moves to the table `failed_events` of the receiving service, and the service logs an `ERROR`. An outage of the
mail server therefore only delays an alert e-mail. In rare cases a parent gets the same e-mail twice.

Published events are kept for 14 days and the ids of handled events for 30 days. Unsent and failed events are never deleted
automatically. Every service that sends or receives events has these commands:

```bash
docker compose exec learning python -m app.events report             # not sent, waiting for another attempt, failed
docker compose exec learning python -m app.events retry EVENT_ID     # after fixing the cause of a failed event
docker compose exec study    python -m app.events replay --hours 2   # senders only: after Redis lost data
```

Redis writes to disk once a second, so a crash can lose the last second of events. Run `replay` in `identity`, `study` and
`learning` after such a crash. Receivers skip the events they already handled.

**Why not Kafka or sagas?** Five kinds of events on one machine do not need a Kafka broker, which costs 0.5–1 GB of memory;
the outbox would be needed with Kafka as well. No operation has to be undone across services, which is what a saga is for.
Reconsider Kafka when the system runs on several machines, sends thousands of events per second, or needs a long event
history. Reconsider sagas when an operation must succeed or be undone in several services, such as a payment.

**LLM.** Services call one Ollama or vLLM server over HTTP (`LLM_BACKEND`, `OLLAMA_BASE_URL`, `VLLM_BASE_URL`). Each service
limits its own parallel generations with `MAX_CONCURRENT_GENERATIONS` (study 2, learning 1, practice 1).

## Settings

`sh scripts/init_env.sh` adds every missing secret to `.env` and keeps those that are there. `docker-compose.yml` gives each
service only the secrets it needs. Settings for one service go into `config/<name>.env`; see [config](../config/README.md).

## Changing things

- **Schema**: add a numbered file in `services/<name>/migrations/` and update `app/models.py`. All files run at every start,
  so each statement must be safe to repeat.
- **A call or an event**: change the receiver first in a way that accepts both forms, then the sender.
- **A new path**: add it to `gateway/nginx.conf` and `tests/contract/routes.txt`.
- `python scripts/check_boundaries.py` fails when a service imports another one.

Tests: see [Development](../README.md#development).

## Moving the data of the old single backend

For an installation that ran `backend-ai`. The old database is only read. Plan for some minutes without the app.

1. **Before.** On the old version, wait until no document is processing and no submission is being judged. Back up the
   volumes `pg_data`, `minio_data` and `qdrant_data`. Then stop the old containers with `docker compose down` (without
   `-v`, which would delete the data).
2. **Settings.** Run `sh scripts/init_env.sh`. Keep `POSTGRES_*`, `MINIO_ROOT_*`, `MINIO_BUCKET`, `QDRANT_COLLECTION` and
   `JWT_SECRET` as they are. No longer used: `DATABASE_URL`, `INDEX_DATABASE_URL`, `INDEX_MINIO_ACCESS_KEY`,
   `INDEX_MINIO_SECRET_KEY`, `INDEX_JOBS_ENABLED`, `JUDGE_MODE`, `AUTO_MIGRATE_SCHEMA`, `UVICORN_RELOAD`.
3. **Images.** `docker compose build`
4. **Rehearse.** This copies and checks everything, then rolls back:

   ```bash
   sh ops/split_database/run.sh --dry-run
   ```

   It stops at any difference: row counts, checksums, or references to a user or document that does not exist.
   `POSTGRES_USER` must be a superuser; if it is not, name one: `PG_ADMIN=postgres sh ops/split_database/run.sh --dry-run`.
   A warning about files that are not in the bucket means that those documents could not be opened before either.
5. **Copy and start.**

   ```bash
   sh ops/split_database/run.sh
   docker compose up -d --wait
   bash scripts/smoke_test.sh
   docker compose exec judge python -m judge.selftest
   ```

6. **Check** with real accounts before you let users in: sign in, open a document, ask about it, open a class test.

Qdrant and the document files stay where they are; nothing is indexed again.

**Going back**: `docker compose down`, check out the commit before the split (`1aa5cd5`), restore the old `.env`, and start
it. It finds its database unchanged; what users did since the copy is lost. To copy again later, use `--replace`.

The old database can be dropped once you are sure that you will not go back.

## Known limits

- Identity is needed by every signed-in request. When it is down, so is everything that needs an account.
- Stars and alerts from a chat, and the clean-up after an account is deleted, arrive a moment later.
- All services run on one machine. The images do not depend on that, but the Compose file does.
