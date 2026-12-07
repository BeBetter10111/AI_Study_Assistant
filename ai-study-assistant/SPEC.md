# AI Study Assistant microservices migration

## Goal

Move the application from a modular FastAPI backend with separate workers to
independently deployable services with clear data ownership. Start with document
indexing and search, then extract inference and code practice in separate
releases. Use the grade 6 Math flow and the code-practice flow as compatibility
checks throughout the migration.

React calls FastAPI through the existing public API. Preserve the public
request and response shapes, status codes, chat SSE events, practice WebSocket
events, and authentication and family rules. Document and approve any public
contract change separately.

## Current architecture

| Area | Current implementation |
| --- | --- |
| Application API | One FastAPI application serves accounts, family profiles, documents, chat, quizzes, exams, lecturer tools, and code practice. |
| Document indexing | `celery-worker` uses the backend image. It downloads originals from MinIO, processes and indexes them, updates `documents` directly, and invalidates the semantic cache. The API queries and deletes index data directly. |
| Inference | `app/core/llm_engine.py` provides text, streaming, and structured generation. Ollama runs as a model server and vLLM can run inside the API process. |
| Code practice | The API serves practice and authoring. A separate Celery worker calls the sandboxed Judge and updates practice state. |

The [README](README.md) describes the local Compose stack and current grade 6
smoke test. Continue using Compose, PostgreSQL, Redis, Qdrant, and MinIO.
Service owners can use separate schemas or databases and roles on the same
PostgreSQL instance. Introduce additional infrastructure when a measured need
justifies it.

## Target architecture

```mermaid
flowchart LR
    Browser[React] --> API[Study API]
    API -->|Original files| MinIO[MinIO]
    API -->|Index and delete jobs| Queue[Redis and Celery]
    Queue --> Index[Document index service]
    Index -->|Index status events| Queue
    Queue --> API
    API -->|Scoped search and mindmaps| Index
    Index -->|Read originals| MinIO
    Index --> Qdrant[Qdrant]
    API -->|Text, stream, structured output| Inference[Inference service]
    API -->|Authorized practice requests| Practice[Practice service]
    Practice -->|Scoped hint material| Index
    Practice -->|Optional text generation| Inference
    Practice --> Judge[Sandboxed Judge]
```

| Boundary | Owns | Internal interface |
| --- | --- | --- |
| Study API | Identity, family, access policy, document catalog and original-file lifecycle, conversations, quizzes and quiz difficulty, exams, and lecturer tools | Public routes for the browser. Resolves caller identity and document access before calling other services. |
| Document index service | Index job state, extraction and OCR, chunks, embeddings, Qdrant writes, search and ranking, and derived knowledge graphs | Versioned queue commands and status events. Private HTTP for scoped search, mindmaps, and any query-embedding operation needed by the cache. |
| Inference service | Model configuration, runtime and capacity, text generation, token streaming, and structured generation | Private HTTP for completion, streaming, and generation against a supplied schema. |
| Practice service | Problem bank and authoring, submissions, verdicts, hints, practice-level state, streaks, and badges | Private HTTP for operations and a result event stream. Celery manages execution jobs. Judge executes code over its existing private interface. |

Each extracted service owns its migrations, schema credentials, and write
paths. Internal interfaces carry IDs and versioned data. Apply caller
authentication, bounded timeouts, and appropriate request and concurrency
limits at each internal boundary. Expose the frontend and public API to
users and keep service endpoints private. Keep the Judge on its restricted
network.

## Document indexing and search

### Upload and status

1. The Study API authorizes the upload and records an upload intent. It stores
   the original in MinIO. Once storage succeeds, it updates the catalog and
   records the index command in an outbox in the same database transaction.
   Keep the existing `503` response when the request cannot enqueue the job.
   Fence the failed revision against late delivery on this path. Reconcile
   abandoned uploads, ambiguous broker acknowledgements, and orphaned originals
   after partial failure.
2. An outbox publisher dispatches the command to the document index service.
   The service records its own job state and publishes durable status updates.
   The Study API projects those updates into the current document statuses
   `pending`, `chunking`, `embedded`, and `failed`. An `embedded` update
   represents searchable content.
3. A command contains a schema version, job ID, document ID and index
   revision, object key, media type, owner ID, and library metadata when
   applicable. A status update includes the same job and document identity,
   a monotonic position in the job lifecycle, and a user-safe reason on failure.
   Carry the IDs into logs. Preserve the library and personal queue priorities.

Assume messages can arrive more than once or out of order. Use the job ID and
document revision for deduplication. Reuse deterministic point IDs for retries
of the same revision. Choose bounded retries for transient failures, a
recoverable terminal failure state, and a way for operators to replay or
reconcile missed work. Publish lifecycle changes from durable state. A late
message must never overwrite the status of a newer revision.

### Reading, deletion, and caching

- The Study API derives access from the authenticated account. Forward a
  server-built scope for personal and family documents, grade, textbook series,
  shared material, and applicable administrator access. The index service
  applies that scope to dense, sparse, and expanded retrieval, including a
  request for one document ID. Use the same scope for chat, quiz, and mindmap
  sources. Preserve the existing narrower scope of practice hints.
- Include document IDs and index revisions in returned hits. Before using hits,
  verify that they are from the readable, published catalog revisions. Apply
  the same protection to cached answers and their citations. Original file
  downloads use current Study API authorization.
- Record a durable deletion or replacement revision and suppress access to
  superseded data through the catalog. Index deletion jobs record a revision
  fence and clean up Qdrant and graph data. An older indexing job or status
  event cannot republish superseded content. Reconcile physical cleanup
  after crashes or late writes. Keep the existing public deletion behavior
  and test the accepted and rejected cases explicitly.
- Keep semantic answer caching with the Study API. Index readiness, replacement
  and deletion, family membership, grade, series and model identity all
  affect cache scope or invalidation. Include the effective model and embedding
  fingerprints when comparing cached answers across releases.

## Inference and code practice

- **Inference.** Reuse the Ollama and vLLM adapters behind a private service
  client. Return generation errors, completion markers, model identity and
  available timing data. Propagate cancellation where the runtime supports it.
  The Study API builds prompts, validates structured output, checks child-mode
  input and output, and owns what is streamed to a learner. Preserve the quiz
  schema and server-authoritative difficulty. A partial response or error
  cannot become a cached answer.
- **Practice.** Move the practice state and worker orchestration together.
  The Study API forwards authenticated actor and resource context and relays
  status over the public API and WebSocket. The practice service persists
  verdicts and applies awards exactly once per qualifying event, even if a
  job is delivered repeatedly. Keep Judge execution and isolation checks
  on the current sandbox boundary. Use the document index and inference
  interfaces for hints and authoring where needed.

## Release sequence and operations

1. **Index job ownership.** Route uploads through a versioned job contract.
   Run the indexing worker from a separately built and tagged image. Move
   catalog status updates to the event consumer in the Study API. Cover
   in-flight legacy messages and the deletion race in the rollout plan.
2. **Index read ownership.** Move search, mindmaps, and any cache embedding
   calls behind the index service. Backfill or map existing index revisions so
   existing documents stay searchable. Remove direct API access to Qdrant and
   derived graph tables after the cutover is verified. This completes the first
   service extraction.
3. **Inference.** Switch supported callers to the remote client using a
   reversible configuration change. Run Ollama locally and verify vLLM
   compatibility in an environment with its required runtime.
4. **Practice.** Migrate the practice tables and deployment, drain or reconcile
   queued submissions, and switch the public API to the private practice
   contract. Verify the sandbox, result delivery, and award idempotency.

For each phase, define health and readiness checks, independent image tags,
staging smoke tests, and rollback steps. Document how old and new producers
and consumers coexist during the deployment and how to drain or replay jobs
on rollback. Keep one authoritative writer for each state during cutover.

Measure upload-to-searchable time, ingestion queue delay and failures,
inference time to first token and total latency, and submission-to-verdict
time. Record sample counts, model, hardware, worker settings, workload, and
cold or warm state. Compare like workloads before attributing a difference
to a service extraction.

## Acceptance criteria

| ID | Evidence |
| --- | --- |
| AC1 | Each extracted service has a documented contract, data owner, independent image and health check, and tested cutover and rollback steps. |
| AC2 | A grade 6 library upload becomes searchable through the existing API. Existing documents remain readable after cutover. Duplicate jobs, worker restarts, storage or broker failure, and deleting during indexing leave catalog and search results consistent. |
| AC3 | Chat and stream, quiz, mindmaps and citation downloads respect personal, family, grade and series scope, including requests by ID and cached answers after scope changes. Grade 6 chat cites a readable source, child output passes safety checks before display, and the quiz can be submitted with server-selected difficulty. Include primary, adult and parent regressions. |
| AC4 | Inference extraction supports text, streaming, and schema-constrained generation. Test failure, timeout, cancellation, and cache isolation across model changes. Record which model runtimes were exercised. |
| AC5 | Practice extraction delivers verdicts over the existing API and WebSocket and preserves submission history, hints and progression. A repeated delivery cannot award the same result twice. Judge passes the existing isolation self-test. |
| AC6 | Reproduction commands, CI and local results, service availability, performance samples, and unresolved verification are recorded. Run the grade 6 and code-practice smoke flows on a local or staging stack when the dependencies are available. |

### Acceptance evidence

| ID | Local evidence and remaining verification |
| --- | --- |
| AC1 | The document index has versioned contracts, distinct roles and queues, an image definition, readiness checks and [release and rollback commands](README.md#document-index-cutover-and-rollback). The Compose model renders. A live build, independent restart and rollback rehearsal are pending. |
| AC2 | Contract tests cover duplicate and reordered events, lost status publication, restart recovery and cleanup acknowledgement. Revision 0 compatibility and grade 6 ingestion require a live index. SQLite route tests for upload failures and delete responses are blocked locally. |
| AC3 | Contract tests cover scoped response validation, rejection of stale hits and cache key separation by model and embedding. Live primary, adult and parent regressions and the grade 6 chat and quiz flow are pending. |
| AC4 | Inference extraction is a later cutover. |
| AC5 | Code practice extraction is a later cutover. |
| AC6 | [Local results and reproduction commands](TASK.md#local-results) are recorded. There are no new live performance samples. |
