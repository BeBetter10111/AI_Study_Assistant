# Document index cutover and rollback

The default Compose file runs the legacy topology. The index overlay adds a separately tagged
`document-index` image for the query API and ingestion worker. Study owns the catalog, original files,
outbox and status projection. The index service owns job state, Qdrant vectors and derived graphs.

## Baseline and private contracts

| Flow | Public behavior and store ownership |
|---|---|
| Upload and polling | Upload returns 201 with `document_id` and `status`. MinIO failure returns 502 and broker failure returns 503. Status polling returns the filename, status and any safe error. The legacy worker read MinIO, wrote Qdrant and graphs, updated `documents` directly, and invalidated Redis cache entries. The Study status worker projects versioned jobs into `pending`, `chunking`, `embedded` and `failed`. |
| Delete and download | Owners and admins can delete. A recent pending upload returns 409 and an unavailable index returns 502. A 204 commits catalog removal and durable cleanup of the original, vectors and graph. Citation downloads authorize the current caller in Study before streaming the original from MinIO. |
| Retrieval | Chat, stream, homework, quiz, graph facts, mindmaps, exams, lecturer authoring and practice hints use scoped reads. Study resolves family, grade, series, shared material and applicable admin access. Practice hints, exams and lecturer authoring retain owner scope. |
| Response and cache | Chat SSE keeps `step`, `token`, `result` and `error` events. Child output is buffered for safety checks. Quiz difficulty comes from Study. Redis semantic cache keys use the readable corpus, user scope, the active inference model and the embedding fingerprint. A cached citation must still match a readable published revision. |
| Practice | The existing practice worker calls the private Judge and updates stored submissions and progression. `/api/practice/ws` receives verdict and progression events through Redis. Use seeded problem `tong-hai-so` for release smoke checks. |

The signed Celery queues are `document-index-v1` and `document-status-v1`. Commands carry version,
`job_id`, `document_id`, `revision`, action, owner ID, original object key, media type and optional
library metadata. Events reuse the IDs and carry position 1 for `chunking` or position 2 for a terminal
outcome, plus a safe reason on failure. Study relays unacknowledged commands. The index worker stores
the last event before publishing and resends it on redelivery. An inert broker probe preserves the
upload 503 response even when an acknowledgement is ambiguous. Study fences failed uploads and cleans
up abandoned intents and originals.

Library and personal queue priorities are 0 and 6. Indexing uses up to four attempts for transient
failures. An unreadable file or missing original fails the job. The default soft and hard job limits
are 40 and 41 minutes. Physical deletion retries with bounded backoff. Index writes serialize by document,
and Qdrant point IDs include the revision for retry stability. Cleanup runs again after a terminal deletion
or failed index revision. Study suppresses deleted and superseded revisions before using search results.

The private HTTP API uses the service bearer token. The same secret signs queue messages.
`POST /v1/search` accepts a query and authorized document ID/revision pairs. Dense, sparse and expanded
retrieval all apply those pairs. Hits include the pair and existing citation fields.
`POST /v1/facts` and `POST /v1/mindmap` read graphs for authorized revisions.
`POST /v1/embedding` returns the query vector and active fingerprint. The API limits JSON bodies to
1 MiB and concurrent reads to four by default. The Study client defaults to a 25-second timeout.
`GET /health` reports liveness and authenticated `GET /v1/ready` checks the index database and Qdrant.
The index services have no host port bindings.

## Starting and verifying a staged release

1. Apply the Study migrations, including `012_document_index_outbox.sql`. Create distinct non-superuser
   logins such as `asa_study` and `asa_index` in staging. Run the role setup as the PostgreSQL deployment
   administrator to give the index role its own schema and transfer the existing graph tables in place.

   ```bash
   docker compose exec -T postgres sh -c 'exec psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v study_role=asa_study -v index_role=asa_index' \
     < backend-ai/scripts/provision_index_roles.sql
   ```

   Put the Study and index runtime DSNs in `DATABASE_URL` and `INDEX_DATABASE_URL`, respectively.
   Set `AUTO_MIGRATE_SCHEMA=false` for the Study runtime login and apply Study migrations as the deployment
   administrator. The index service applies its own job schema. Grant temporary
   `SELECT, INSERT, UPDATE, DELETE` on `kg_nodes` and `kg_edges` to the Study runtime login for legacy graph
   access during the jobs-only phase. Set `INDEX_SERVICE_TOKEN`, `INDEX_MINIO_ACCESS_KEY` and
   `INDEX_MINIO_SECRET_KEY` in the deployment environment. Give the index MinIO principal permission to read
   original objects and the bucket location. Put index-specific RAG, OCR and graph settings in `.env.index`.
   Match the existing Qdrant collection, embedding model and sparse settings during the compatibility period.

2. Pause legacy uploads and deletes while switching producers. Drain the legacy `celery` ingestion queue
   and check for active, reserved or scheduled tasks and pending legacy documents. Start the services with
   `INDEX_JOBS_ENABLED=false` and a blank `INDEX_SERVICE_URL`. After both new workers are healthy, set
   `INDEX_JOBS_ENABLED=true` and recreate Study. This enables the versioned producer and fenced in-process reads.
   The legacy worker processes only revision 0.

   ```bash
   dc_index() { docker compose -f docker-compose.yml -f docker-compose.index.yml "$@"; }
   INDEX_JOBS_ENABLED=false dc_index up -d --build
   dc_index ps
   INDEX_JOBS_ENABLED=true dc_index up -d backend-ai
   dc_index exec backend-ai python -m app.document_index.operations report
   dc_index logs --timestamps backend-ai document-index-worker study-status-worker
   ```

   CD publishes the independent index image. Pin `INDEX_IMAGE` and `STUDY_IMAGE` to the desired
   registry tags for staging.

3. Set `INDEX_SERVICE_URL=http://document-index-api:8010` and recreate Study. Existing points without a
   revision and existing graphs map to revision 0. The catalog includes old shared textbooks with a missing
   series label. Verify a previously embedded document using the same compatibility flow as a new one.
   An operator can queue a new revision of an existing original or retry dispatch of a pending job.

   ```bash
   dc_index exec backend-ai python -m app.document_index.operations rebuild DOCUMENT_ID
   dc_index exec backend-ai python -m app.document_index.operations replay JOB_ID
   dc_index restart document-index-worker
   ```

   After verifying the remote reads in staging, revoke the temporary Study grants on the graph tables and
   stop the drained legacy worker before applying the cutover overlay. It moves Qdrant to the index-only network and drops the host ports for
   PostgreSQL, Redis and MinIO. For the production frontend, load `docker-compose.prod.yml` before
   the index overlays.

   ```bash
   dc_index stop celery-worker
   docker compose -f docker-compose.yml -f docker-compose.index.yml -f docker-compose.index-cutover.yml up -d
   ```

Run the [grade 6 demo](grade-6-demo.md) through upload, status polling, search-backed chat, stream,
citation download and quiz submission. Compare a grade 6 learner, a primary learner from a different grade
and an adult. Use a parent and managed child to check family documents and a child's series change.
Check a denied direct ID and a cached question after changing series. Verify a recent queued delete returns
409 and a running delete hides the catalog entry immediately. Restart the index worker mid-upload and check
that the same revision becomes searchable. Seed and submit `tong-hai-so` to check the existing practice
verdict flow. Use the Judge self-test from the [practice setup](code-practice.md#setup).

## Rollback

Remove the cutover overlay, restore the temporary graph grants and recreate Study with a blank
`INDEX_SERVICE_URL` to roll back reads. Keep both workers and the Study relay running for in-flight
versioned jobs. To switch the upload producer back, also set `INDEX_JOBS_ENABLED=false`, retain
`INDEX_RELAY_ENABLED=true` and start the legacy worker. The legacy worker writes only revision 0 status.
The status worker remains the catalog writer for versioned jobs until they drain.

Use `operations report` to check the outbox and `operations replay JOB_ID` to retry pending work. Wait for
upload intents, ready jobs and cleanup to drain before stopping the versioned workers or rolling Study
back to a build without revision checks. Before deploying a pre-migration Study build, restore the graph
table grants and the catalog cascade constraints from `004_knowledge_graph.sql`. The pre-migration
delete path depends on those constraints. Restore the previous `INDEX_IMAGE` tag separately for a
compatible index image rollback.

Live comparisons need queue delay, ingestion-to-searchable and submission-to-verdict
samples under the same workload and hardware. The Ollama result in the [grade 6 demo](grade-6-demo.md#verification-and-measurements) measured inference with one
supplied passage.
