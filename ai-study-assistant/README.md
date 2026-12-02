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

## Child mode (school learners, cấp 1)

Setting a **school grade** (1–12) in the profile turns on child mode for that account. Adults (no grade) are not
affected. Code: `backend-ai/app/kids/`.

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
