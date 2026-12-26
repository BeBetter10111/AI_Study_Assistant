# AI Study Assistant

A study assistant that answers questions from the learner's own documents, generates quizzes, and coaches code
practice. Difficulty adapts to each learner with reinforcement learning (RL).

## Features

- **Q&A with citations**: retrieval-augmented generation (RAG) over uploaded documents, with no web search
- **Quizzes**: generated from the documents, with RL-adjusted difficulty
- **Code practice**: Python submissions judged in a sandbox, with error diagnosis and three levels of hints
- **Child mode**: grade-aware answers, safety checks, a textbook library and homework hints for grades 1–12, plus a
  Kids interface for grades 1–5

## Architecture

Microservices behind one gateway; each service has its own database. [Architecture](docs/architecture.md) explains how they
work together.

| Component | Role |
|---|---|
| `frontend/` | React + Tailwind CSS |
| `gateway/` | nginx, the only public entry to the API (port 8000) |
| `services/identity` | Accounts, sign-in, classes |
| `services/study` | Documents, chat, quizzes, exams, speech |
| `services/learning` | Kids mode, family reports, class tests |
| `services/practice` | Code practice (API and worker) |
| `services/document_index` | Reading, embedding and searching documents (API and worker) |
| `services/judge` | nsjail sandbox for submitted code, with no Internet access |
| `libs/asa_common` | Code shared by the services |
| PostgreSQL, Qdrant, MinIO, Redis | Databases, vectors, files, queues and events |

The LLM runs on an Ollama or vLLM server that the services call over HTTP.

## Getting started

You need Docker with Compose 2.24 or later and a running LLM server. The MinIO image comes from Docker Hardened Images: run
`docker login dhi.io` once with a free Docker account, or name another image in `MINIO_IMAGE`.

1. Create the secrets in `.env`:

   ```bash
   sh scripts/init_env.sh
   ```

   For Ollama, add `LLM_BACKEND=ollama`, `OLLAMA_BASE_URL` and `OLLAMA_MODEL_NAME`; for vLLM, `VLLM_BASE_URL`. The
   containers must be able to reach that server.
2. Create `frontend/.env.local` with `VITE_API_BASE_URL=http://localhost:8000/api`.
3. Start the stack:

   ```bash
   docker compose up -d --build --wait
   ```

4. Register an account in the app, then make it an admin and load the sample coding problems:

   ```bash
   docker compose exec identity python -m scripts.set_role <email-or-username> Admin
   docker compose exec practice-worker python -m scripts.seed_problems problems/ --publish
   ```

If you ran the version with a single `backend-ai`, move its data first:
[Moving the data](docs/architecture.md#moving-the-data-of-the-old-single-backend).

| Service | URL |
|---|---|
| Frontend | http://localhost:5173 |
| API | http://localhost:8000 |
| Qdrant dashboard | http://localhost:6333/dashboard |
| MinIO console | http://localhost:9001 |

## Development

```bash
# Services restart when their code changes
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d

# Tests of one service (or of libs)
pip install -r requirements-ci.txt
export PYTHONPATH="$PWD/libs"
(cd services/study && ruff check . && python -m pytest -q)

(cd frontend && npm run lint && npm run build)
python scripts/check_boundaries.py       # no service uses the code of another one
sh tests/e2e/run.sh                      # the whole system in Docker with a fake LLM, on its own ports and volumes
```

Schema changes go in a new numbered file in `services/<name>/migrations/`. The files run again at every start, so keep each
statement idempotent.

GitHub Actions runs the same checks (`.github/workflows/` in the repository root). `cd.yml` publishes the images and, once
`DEPLOY_ENABLED` is set, deploys them with `scripts/deploy.sh`.

## Constraints

- Response time per query ≤ 800 ms
- No free-form web search; answers rely only on the documents
- LLM inference distributed across 4 NVIDIA A16 GPU cores without overflowing VRAM
- Everything is packaged with Docker

## More documentation

- [Architecture](docs/architecture.md): services, calls and events, moving old data
- [Child mode](docs/child-mode.md): safety rules, textbook library, homework coach and evaluation
- [Code practice](docs/code-practice.md): judge setup, hints, levels, migrations, AI problem authoring and deployment
- [RAG evaluation](docs/evaluation.md): RAGAS scoring and scheduled runs
- [Grade 6 Math demo](docs/grade-6-demo.md): walkthrough, regression tests and measurements
- [Document index service](docs/document-index.md): indexing, private API and operations
- [Problem file format](services/practice/problems/README.md)
