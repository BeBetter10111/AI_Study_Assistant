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

| Component | Role |
|---|---|
| `frontend/` | React + Tailwind CSS |
| `backend-ai/` | FastAPI, RAG and RL engine, Celery workers |
| PostgreSQL | Users, quizzes, attempt history |
| Qdrant | Vector store |
| MinIO | Original document files |
| Redis | Celery broker and cache |
| Judge | nsjail sandbox for submitted code, with no Internet access |

The LLM runs locally through Ollama or vLLM.

## Getting started

You need Docker with Compose and a running LLM server.

1. Create `.env` in this directory. Set `JWT_SECRET` and `JUDGE_TOKEN` to separate random values
   (`openssl rand -hex 32`). For Ollama, set `LLM_BACKEND=ollama`, `OLLAMA_BASE_URL` and `OLLAMA_MODEL_NAME`; the
   default backend is vLLM. The backend container must be able to reach the LLM server.
2. Create `frontend/.env.local` with `VITE_API_BASE_URL=http://localhost:8000/api`.
3. Start the stack:

   ```bash
   docker compose up -d --build
   ```

4. Register an account in the app, then make it an admin and load the sample coding problems:

   ```bash
   docker compose exec backend-ai python -m scripts.set_role <email-or-username> Admin
   docker compose exec practice-worker python -m scripts.seed_problems problems/ --publish
   ```

| Service | URL |
|---|---|
| Frontend | http://localhost:5173 |
| Backend | http://localhost:8000 |
| Qdrant dashboard | http://localhost:6333/dashboard |
| MinIO console | http://localhost:9001 |

## Development

```bash
cd backend-ai && pytest -q && ruff check .
cd frontend && npm run lint && npm run build
```

Schema changes go in a new numbered file in `backend-ai/scripts/migrations/`. The files run again at every backend
start, so keep each statement idempotent. See [code practice setup](docs/code-practice.md#setup) for details.

## Constraints

- Response time per query ≤ 800 ms
- No free-form web search; answers rely only on the documents
- LLM inference distributed across 4 NVIDIA A16 GPU cores without overflowing VRAM
- Everything is packaged with Docker

## More documentation

- [Child mode](docs/child-mode.md): safety rules, textbook library, homework coach and evaluation
- [Code practice](docs/code-practice.md): judge setup, hints, levels, migrations, AI problem authoring and deployment
- [RAG evaluation](docs/evaluation.md): RAGAS scoring and scheduled runs
- [Grade 6 Math demo](docs/grade-6-demo.md): walkthrough, regression tests and measurements
- [Document index service](docs/document-index.md): contracts, cutover and rollback
- [Problem file format](backend-ai/problems/README.md)
