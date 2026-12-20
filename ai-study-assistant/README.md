# AI Study Assistant

An intelligent study assistant — RAG-based Q&A, automatic quiz generation, code practice with AI error diagnosis, and
a study path personalised with Reinforcement Learning.

One AI core shared by every study mode:

| Core | Q&A / Quiz | Code practice |
|---|---|---|
| **RAG** over the learner's documents | answers, generates questions with citations | level 1–2 hints cite the textbook passage related to the error |
| **Local LLM** (Qwen, vLLM/Ollama) | answers, generates quizzes (structured output) | phrases hints; multi-agent problem-authoring pipeline |
| **RL** adjusts difficulty | quiz difficulty | coding level + choosing the next problem |
| **Grounded** (no web search) | relies only on the documents | relies only on real judging results + documents |

## Architecture

- **frontend/** — ReactJS (Tailwind CSS)
- **backend-ai/** — FastAPI + AI Engine (RAG, RL) + Celery worker
- **postgres** — relational data (users, quizzes, attempt history)
- **qdrant** — vector store for RAG
- **minio** — storage for the original document files
- **redis + celery** — asynchronous processing (document ingestion, background judging)
- **judge** — nsjail sandbox that runs submitted code (internal network `judge_net`, no Internet access)
- **practice-worker** — Celery queue `practice`: judges submissions, diagnoses errors, updates streak + level (RL)

See [document index cutover and rollback](#document-index-cutover-and-rollback) for the staged index service.

## Running the project

```bash
cp .env .env.local   # Edit with your actual values.
docker compose up --build
```

- Backend: http://localhost:8000
- Frontend: http://localhost:5173
- Qdrant dashboard: http://localhost:6333/dashboard
- MinIO console: http://localhost:9001

## Key constraints

- Response time per query ≤ 800ms
- No free-form web search (anti-hallucination — Grounded RAG only)
- LLM inference distributed across 4 independent NVIDIA A16 GPU cores, without overflowing VRAM
- The whole architecture is packaged with Docker

## Evaluating RAG with RAGAS

Automatically scores faithfulness, answer_relevancy, context_precision, context_recall
(+ factual_correctness) and measures retrieval/generation latency on a dedicated question set.

```bash
# 1. Create backend-ai/eval/eval_set.jsonl from eval_set.example.jsonl
#    (question, ground_truth, document_id = UUID of an uploaded document)
# 2. Run inside the backend container (Ollama + Qdrant must be running)
docker compose exec backend-ai python -m app.rag.evaluation eval/eval_set.jsonl --tag hybrid
docker compose exec backend-ai python -m app.rag.evaluation eval/eval_set.jsonl --alpha 1.0 --tag dense-only
docker compose exec backend-ai python -m app.rag.evaluation eval/eval_set.jsonl --no-rerank --tag no-rerank
```

JSON + CSV reports are written to `backend-ai/eval_results/`. By default the judge is the Ollama model
in use; prefer a stronger model via `RAGAS_JUDGE_MODEL` (or
`RAGAS_JUDGE_PROVIDER=openai` + `RAGAS_JUDGE_BASE_URL` for an OpenAI-compatible server).
A 3B model used as the judge often yields many `failed` rows and unreliable scores.

### Periodic evaluation

The `ragas-eval` service runs both evaluations on a schedule (`app/rag/eval_scheduler.py`). It is opt-in:

```bash
docker compose --profile eval up -d --build          # or add eval to COMPOSE_PROFILES in .env
docker compose exec ragas-eval python -m app.rag.eval_scheduler --once   # run now
docker compose cp ragas-eval:/home/app/eval_results ./eval_results       # fetch the reports
```

By default it runs daily at 02:00 `Asia/Ho_Chi_Minh` (`RAGAS_SCHEDULE_HOUR`, `RAGAS_SCHEDULE_TZ`; `-1` switches to
every `RAGAS_SCHEDULE_INTERVAL_H` hours). Datasets are `RAGAS_EVAL_SET` and `RAGAS_KIDS_EVAL_SET`; a missing file is
skipped. Reports are kept in the `eval_results` volume.

## Child mode and the Kids interface

Setting a **school grade** (1–12) in the profile turns on child mode for that account. Grades 1–5 open the Kids
interface. Accounts with no grade use the standard chat flow. The backend rules are in `backend-ai/app/kids/`.

| Part | What it does |
|---|---|
| Grade-aware answers (`prompts.py`) | Sentence/length limits per grade band, warm tone, ends with a question for primary grades; Vietnamese fixed replies |
| Safety (`moderation.py`) | Questions about self-harm / abuse get a caring reply with the **111** child-protection hotline; adult or dangerous content is redirected; phone numbers / e-mail / addresses are not processed. Flagged turns are not stored. Answers are checked for unsafe content and stray CJK characters (regenerated once, then stripped). Tokens are not streamed before the check |
| Textbook library (`library.py`) | Admins add textbooks (**Textbook library** page) with grade, subject and series (bộ sách). Learners search their own documents **plus** the books of their grade and series. Lessons ("Bài 12. ...") are detected for citations |
| Homework coach (`homework.py`) | Exercises get graded hints (`💡 Gợi ý 1/3` → `2/3` → `3/3` → `✅ Lời giải`) instead of the answer. Arithmetic answers are checked with the SymPy calculator; hints that would reveal the result are replaced. Writing tasks get ideas and an outline, never a full essay. `KID_HOMEWORK_ENABLED`, `KID_HOMEWORK_HINTS` |
| Quiz RL (`app/rl`) | No speed term for learners; the level moves on the mean of the last 3 answers, after 3 answers at a level |

The keyword safety layer only catches obvious cases; add a learned classifier before real children use the app.

### Evaluating child mode

```bash
# Deterministic checks only (fast, no judge model)
docker compose exec backend-ai python -m app.kids.evaluation eval/eval_set_cap1.example.jsonl --series ket_noi --no-ragas
# + RAGAS on answer rows + an "age-appropriate" judge
docker compose exec backend-ai python -m app.kids.evaluation eval/eval_set_cap1.jsonl --age-judge --tag v2
```

Each row says what should happen (`expect`: `answer` | `hint` | `abstain` | `safety:<category>`) for a given
`grade`; see the docstring of `app/kids/evaluation.py` and `eval/eval_set_cap1.example.jsonl`. The report gives
pass rates for: expected behaviour (per expectation), no answer leak in hints, Vietnamese only, sentence length
within the grade's limit, engagement question, citations — plus RAGAS scores and `age_appropriate` when judged.
By default only the textbook library is searched (`--owner-id` adds a user's own documents). The example set
assumes grade 1–5 textbooks are loaded; write your own questions from the books you loaded for real numbers.

## Grade 6 Math demo

Use a local stack and test accounts. Start the inference server configured by `LLM_BACKEND`. For Ollama, pull
the model named by `OLLAMA_MODEL_NAME` and make the server reachable from the backend container at `OLLAMA_BASE_URL`.
Set `JUDGE_TOKEN` in the local `.env` and then start the stack from the repository directory.

```bash
docker compose up -d --build
docker compose ps
```

1. Open `http://localhost:5173` and register a test admin account. Use its email or username in the command below,
   then sign in again.

   ```bash
   docker compose exec backend-ai python -m scripts.set_role TEST_ACCOUNT Admin
   ```

2. In **Textbook library**, upload the original sample [Toán lớp 6 — Phân số bằng nhau](backend-ai/eval/toan-lop-6-phan-so.md).
   Choose **Grade 6**, **Toán** and **Kết nối tri thức với cuộc sống**. Wait for **Ready**. To test a shared book,
   make a copy with a different filename and upload it under **Dùng chung cho mọi bộ sách**.
3. In a separate browser session, register a learner and select **Grade 6** and **Kết nối tri thức với cuộc sống**
   in **Profile**. You can also add a grade 6 child with that series in an adult account's **Family** page and enter
   the child's session there. Under **Textbooks**, select `toan-lop-6-phan-so.md`.
4. In chat, ask `Quy tắc nhận biết hai phân số bằng nhau là gì?` Check that the answer uses the cross-multiplication rule,
   cites `[1]` next to the supported claim, and shows the matching passage under **Citations**. Use **Download source**
   to confirm the passage against the original. For a series check, change the learner's series to **Chân trời sáng tạo**.
   For a managed child, make that change in the parent's **Family** page.
   The original book should disappear and its saved citation should deny downloading. A shared copy should stay visible.
   Restore the original series before continuing.
5. Keep the sample selected and open **Quiz**. Generate a quiz on `Phân số bằng nhau`, answer a question and continue
   through the result. The current difficulty and next difficulty come from the server. A fresh profile starts at **Easy**.

### Verification and measurements

The regression tests use SQLite with test doubles for Qdrant, MinIO and inference, and exercise the same FastAPI routes
used by the UI. Run the focused backend checks with the dependencies in `backend-ai/requirements-ci.txt`.

```bash
cd backend-ai
pytest -q \
  tests/test_profile.py tests/test_library.py tests/test_child_mode.py tests/test_chatstream.py \
  tests/test_api_flows.py tests/test_reward_and_rl.py tests/test_family.py tests/test_drill.py \
  tests/test_chat_multidomain.py tests/test_semantic_cache.py tests/test_documents_conversations.py \
  tests/test_hybrid_search.py tests/test_knowledge_graph.py tests/test_homework.py tests/test_kid_evaluation.py \
  tests/test_file_check.py tests/test_adaptive.py tests/test_spelling.py tests/test_word_problems.py \
  tests/test_reading.py tests/test_flashcards.py tests/test_writing.py tests/test_formula_extraction.py
ruff check .
cd ../frontend
npm run lint
npm run build
```

Local checks passed on Windows with Python 3.14 (511 pytest cases), Ruff 0.6.9, and both frontend commands.

When running on a live local stack, record the sample count, model/backend and GPU or CPU, worker concurrency, input
size, warm or cold start, and cache status. Capture errors and retries along with successful timings.

| Flow | What to record |
|---|---|
| Chat | In the `/api/chat/query/stream` result event, collect `ttft_ms`, `latency_ms` and `cached`. School profiles buffer tokens until safety checks finish, so use the arrival of `result` in the browser for visible wait time. Sample uncached and cached requests separately. |
| Ingestion | Record when the upload starts and is accepted, then poll `/api/documents/{id}/status` at a fixed interval for `chunking` and `embedded`. Report the interval and verify that a scoped chat query retrieves the book. Compare with `docker compose logs --timestamps celery-worker` for the corresponding document ID. |
| Code practice | With the sample problems seeded as described below, submit a known solution and time the transition from submission to `running` and the final verdict. Use the WebSocket updates or poll the submission endpoint at a fixed interval. Record the sandbox execution time separately from the end-to-end time. |

In the local verification run, Ollama 0.40.21 with `qwen2.5:7b` produced the correct cross-multiplication rule with
`[1]`. The single request used the grade 6 chat prompt and one 609-character passage from the sample, loaded the model
on an AMD Ryzen 5 7430U CPU, and generated 61 tokens. The first token arrived after 71.8 seconds. Inference and the
output safety check took 89.5 seconds in total. The passage was supplied directly to the prompt. Docker Desktop's
engine returned HTTP 500 for `docker compose ps`, leaving the full stack run and ingestion and judge timings pending.

Use these measurements to decide whether inference, ingestion or the practice judge needs independent scaling or release.
The current stack uses FastAPI and the existing workers for these flows.

## Document index cutover and rollback

The default Compose file runs the legacy topology. The index overlay adds a separately tagged
`document-index` image for the query API and ingestion worker. Study owns the catalog, original files,
outbox and status projection. The index service owns job state, Qdrant vectors and derived graphs.

### Baseline and private contracts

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

### Starting and verifying a staged release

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

Run the [grade 6 demo](#grade-6-math-demo) through upload, status polling, search-backed chat, stream,
citation download and quiz submission. Compare a grade 6 learner, a primary learner from a different grade
and an adult. Use a parent and managed child to check family documents and a child's series change.
Check a denied direct ID and a cached question after changing series. Verify a recent queued delete returns
409 and a running delete hides the catalog entry immediately. Restart the index worker mid-upload and check
that the same revision becomes searchable. Seed and submit `tong-hai-so` to check the existing practice
verdict flow. Use the Judge self-test from the [practice setup](#setup).

### Rollback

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

See [TASK.md](TASK.md#verification-and-handoff) for local checks and [SPEC.md](SPEC.md#acceptance-evidence) for
acceptance evidence. Live comparisons need queue delay, ingestion-to-searchable and submission-to-verdict
samples under the same workload and hardware. The earlier Ollama result above measured inference with one
supplied passage.

## Code practice

Python submissions are judged in a sandbox, with deterministic error diagnosis + 3-level hints, an RL-adjusted level, streak/badges,
and a multi-agent problem-authoring pipeline. Every right/wrong conclusion is deterministic code run in the sandbox; the LLM only phrases hints
and drafts problems.

```
Browser ──POST /api/practice/problems/{slug}/submissions──► backend-ai ──Celery (queue practice)──► practice-worker
     ▲                                                                                          │ HTTP + token
     └──── WebSocket /api/practice/ws ◄── Redis pub/sub ◄── verdict, streak, level ◄───────────┤
                                                                                     judge (nsjail, judge_net)
```

- **Level 1–2 hints** search the learner's uploaded documents (hybrid search, only their own documents) for the passage about
  the concept behind the error (recursion, complexity, reading data...) and cite it right under the hint. Only passages with
  cosine similarity >= `PRACTICE_MATERIAL_MIN_SIMILARITY` (default 0.45) are cited. **Level 3** is the smallest counterexample, found
  by running the submission side by side with the reference solution.
- **Level (RL)**: the same policy as the quiz (`app/rl/agent.next_index`), with its own signal for code
  (`app/rl/reward.compute_practice_reward`): solving with few wrong attempts and few hints => level up; 3 wrong attempts without solving
  => level down. The level only changes when the evidence points the right way (solving an easier problem doesn't level up, getting stuck on a harder one doesn't level down).
  `GET /api/practice/me/level` returns the level and the next problem to do.
- **Streak + badges** are counted in Vietnam time, only for the first AC of each problem; draft problems don't count.

### Setup

1. Add to `.env`:

   ```bash
   JUDGE_TOKEN=<openssl rand -hex 32>   # required; shared by the backend and the judge
   JUDGE_URL=http://judge:8080
   JUDGE_MODE=http                       # "local" = run without a sandbox, only for trying on a dev machine
   # Optional: PRACTICE_MATERIAL_MIN_SIMILARITY=0.45, PRACTICE_WORKER_CONCURRENCY=4, JUDGE_MAX_PARALLEL=4,
   #           PRACTICE_LLM_HINTS=true, PRACTICE_COUNTEREXAMPLE_RUNS=40
   ```

2. Start and check the sandbox (the `judge` container runs `privileged` so nsjail can create namespaces):

   ```bash
   docker compose up -d --build
   docker compose exec judge python -m judge.selftest
   ```

3. Load the sample problems and grant admin rights:

   ```bash
   docker compose exec practice-worker python -m scripts.seed_problems problems/ --publish
   docker compose exec backend-ai python -m scripts.set_role <email-or-username> Admin
   ```

The database schema has one source: `backend-ai/scripts/migrations/*.sql`, applied in file-name order. An empty
Postgres volume is initialised from them, and an existing database is upgraded automatically when the backend starts
(`AUTO_MIGRATE_SCHEMA`). Every file is idempotent and never deletes user data. If auto-migration is turned off, run
them all in order:

```bash
for f in backend-ai/scripts/migrations/*.sql; do
  docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" < "$f"
done
```

To change the schema, add a new numbered file (e.g. `008_feature.sql`) and update the SQLAlchemy models. Keep every
statement idempotent (`IF NOT EXISTS` / `IF EXISTS`): the files run again at every backend start.

### Authoring problems with AI (multi-agent)

Administrators go to **Problem admin → Generate with AI**. Pipeline: Author → Reference solver → Test designer → *sandbox runs
the reference solution* → Independent solver (reads only the statement) → *compare results in the sandbox*, on a mismatch the Arbiter decides → Reviewer.
Generated problems are always in **draft** status; each agent's log and the level of agreement are shown for the administrator to review.
Format for handwritten problems: `backend-ai/problems/README.md`.

### Deployment

The CD workflow also builds and pushes the `judge` image (`backend-ai/Dockerfile.judge`), and after every deploy runs
`docker compose exec -T judge python -m judge.selftest` — if the sandbox doesn't isolate correctly, the release is rolled back.
On the server, `docker-compose` must point the `judge` service to `ghcr.io/<owner>/<repo>/judge:${IMAGE_TAG}`.
