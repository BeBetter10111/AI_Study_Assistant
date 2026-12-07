# Microservices migration tasks

[SPEC.md](SPEC.md) defines the target, contracts, and acceptance criteria.
Start with Milestones 1 and 2 for document indexing and search. Treat inference
and code practice as separate cutovers with their own verification.

## Milestone 0 · Confirm the baseline

- [x] Read [AGENTS.md](AGENTS.md), [README.md](README.md), the Compose files, and [CI](.github/workflows/ci.yml) and [CD](.github/workflows/cd.yml). Check the working tree and preserve existing changes.
- [x] Trace upload, document status, deletion, and download through `backend-ai/app/api/endpoints/documents.py` and `backend-ai/app/worker/tasks.py`. Trace search through chat, quiz, mindmap, and practice hints. Record which components read and write each store.
- [x] Record current public API and event behavior in the [README baseline](README.md#baseline-and-private-contracts).
- [x] Probe the local stack and continue with local tests. Docker Desktop's Linux engine pipe was unavailable. The grade 6 and seeded practice smoke flows and comparable timings remain pending.

## Milestone 1 · Extract index jobs and status updates

- [x] Define versioned index and deletion commands, job lifecycle events, and their IDs and revision fields. Specify retryable errors, terminal failures, timeout handling, and deduplication.
- [x] Define the worker image, process entry point, health check, database role and job schema. Reuse the existing extraction, lesson tagging, OCR, embedding and ranking modules.
- [x] Add a durable publish path for upload and delete commands. Record upload intent before writing MinIO, commit successful catalog changes with the outbox entry, and reconcile abandoned work and orphaned files.
- [x] Move versioned catalog status transitions to a Study-owned event consumer. Persist worker job state and outbound status updates. Preserve priority ordering and monotonic status projection.
- [ ] Fence document deletion and rebuilds by revision. Verify that catalog reads suppress deleted or superseded content and that workers reconcile stale index points and graph data after a race or crash.
- [ ] Specify how to drain legacy jobs, switch producers and consumers, and replay pending work after a rollback. Verify there is one catalog status writer in each rollout state.

**Checkpoint.** The worker can be released independently. The Study API owns
the catalog and receives status through the internal contract. Evidence covers
AC1 and the upload and failure-handling portions of AC2.

## Milestone 2 · Move search and graph reads behind the index service

- [x] Define private search and mindmap contracts. Pass ACL scope derived by the Study API and return the document ID, index revision, and existing citation information. Define how cache consumers get query embeddings and the active embedding fingerprint.
- [x] Route chat, streaming chat, homework, quiz, graph facts, mindmaps, practice hints, exams, and lecturer authoring through the client for the enabled deployment.
- [ ] Preserve grade, series, shared material, family and administrator rules. Filter direct IDs and revalidate the catalog's published, readable revisions before using hits or cached citations. Check that scope and index changes invalidate applicable cache entries.
- [ ] Plan the backfill or compatibility mapping for existing vectors and graphs. Verify existing documents before switching reads, including old shared-series data. Remove direct Study API access to the index stores and derived graph state once the read cutover is verified.
- [ ] Run the grade 6 demo through upload, polling, search, chat, citation download, and quiz submission. Cover primary, adult, and parent behavior. Test queued and running deletes, reordered status events, restart recovery, and denied direct IDs.

**Checkpoint.** The first service owns indexing and query paths and can be
deployed independently. Record evidence for AC1–AC3 and the available parts
of AC6.

## Milestone 3 · Extract inference

- [ ] Define private text, streaming, and structured-output contracts around `backend-ai/app/core/llm_engine.py`. Include error behavior, model identity and timing, stream termination, and cancellation.
- [ ] Build an independent service and switch callers through a configurable client. Keep prompt assembly, output validation, and child-mode safety in the calling application. Preserve chat SSE and quiz response shapes.
- [ ] Keep a rollout path to the previous adapter. Verify failure and timeout handling, incomplete streams, model-switch cache isolation, and both Ollama and vLLM behavior where available.
- [ ] Record evidence for AC1, AC3, AC4, and AC6. Record any runtime that requires later verification.

## Milestone 4 · Extract code practice

- [ ] Inventory practice state and its dependencies on identity, document search, and inference. Define internal submission, hint, authoring, and result interfaces using actor and resource IDs.
- [ ] Move problems, submissions, results, practice awards and progression, and the practice worker under one service owner. Backfill with count and ownership checks and plan for queued submissions during cutover.
- [ ] Route current public practice requests and WebSocket events through FastAPI. Continue using the existing private Judge and verify isolation, result delivery, retries, and idempotent progression.
- [ ] Record evidence for AC1, AC5, and AC6. Test the transition and rollback against stored submissions.

## Verification and handoff

- [x] Add document index contract, status ordering, restart, broker recovery, upload, deletion and scope regressions in `backend-ai/tests/test_document_index.py`.
- [x] Run focused `pytest` and `ruff check .` in `backend-ai/`. SQLite-backed checks and a successful full-suite run are pending.
- [ ] Validate the affected Compose configurations. When the stack is available, verify image build, service health, compatibility flows and independent restart behavior. Run the Judge self-test for the practice milestone.
- [x] Update the README with start, smoke test and rollback commands. Record [acceptance evidence](SPEC.md#acceptance-evidence).

### Local results

- Python 3.12 and the cached CI dependencies ran the focused suites with **70 passed**. These use test
  doubles for broker, index storage and inference. Run from `backend-ai/` with the CI dependencies installed.

  ```bash
  pytest -q tests/test_document_index.py tests/test_worker_guard.py tests/test_schema_migrations.py \
    tests/test_hybrid_search.py tests/test_semantic_cache.py tests/test_streaming_helpers.py \
    tests/test_practice_hints.py -k 'not public_route and not old_shared and not parent_scope'
  ruff check .
  ```

- An offline fixture check extracted two tagged chunks from the grade 6 Markdown sample, including
  the cross-multiplication rule. Both sample outputs in `tong-hai-so` matched integer addition.
  The checks used a MinIO test double and exercised no Judge or production embedding model.
- The new upload and scope route tests and the expanded backend suite require SQLite. Windows application
  control blocked the Python 3.12 `_sqlite3` extension. The full suite also hit local filesystem and native
  dependency restrictions. System Python lacked the backend test dependencies.
- `docker compose config --quiet` passed for development, production, the index overlay and the cutover
  overlays. Rendered cutover config placed Qdrant only on `index_store` and exposed no host ports for the
  index API or stores. Image build was blocked by access to Docker Buildx state. Both Docker engine pipes
  were unavailable. Live Postgres role setup, service health, grade 6 and practice smoke checks, rollout,
  rollback and latency measurements remain open.
