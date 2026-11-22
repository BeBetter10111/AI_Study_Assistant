# AI Study Assistant

An intelligent study assistant featuring RAG-based Q&A, automatic quiz and flashcard
generation, and personalized learning paths using Reinforcement Learning.

## Architecture

- **frontend/** — React.js (Tailwind CSS)
- **backend-ai/** — FastAPI + AI Engine (RAG, RL) + Celery worker
- **postgres** — relational data (users, quizzes, and quiz history)
- **qdrant** — vector store for RAG
- **minio** — storage for original document files
- **redis + celery** — asynchronous processing (document ingestion and background scoring)

## Run the Project

```bash
cp .env .env.local   # Edit with your actual values.
docker compose up --build
```

- Backend: http://localhost:8000
- Frontend: http://localhost:5173
- Qdrant dashboard: http://localhost:6333/dashboard
- MinIO console: http://localhost:9001

## Main Constraints

- Time to first token (TTFT) on `/api/chat/query/stream` targets ≤ 2000 ms (`MAX_TTFT_MS`); total answer time depends on answer length and is only logged
- No unrestricted web search (Grounded RAG only, to reduce hallucinations)
- LLM inference is distributed across four independent NVIDIA A16 GPU cores without VRAM overflow
- The entire architecture is packaged with Docker

## Measuring latency

- Each SSE `step` event (`intent`, `search`, `generate`, `verify`) with `status: "done"` carries an `ms` value for that step.
- The final `result` frame of `/api/chat/query/stream` adds `ttft_ms` (request start to first token) and, when the
  backend reports `eval_count` and `eval_duration` (Ollama), `tokens_per_s`. Both are `null` when no token was
  generated (cache hit, tool-only answer) or the backend does not report them. `latency_ms` is the total time.
- A warning is logged when `ttft_ms` exceeds `MAX_TTFT_MS` (default 2000). `MAX_RESPONSE_LATENCY_MS` is kept for
  compatibility and now only produces an info log.

## vLLM tuning (vLLM backend only)

Defaults are unchanged. These settings are passed to `vllm.LLM` only when set:
`LLM_QUANTIZATION` (`awq`|`gptq`|`fp8`), `LLM_DTYPE` (default `auto`), `LLM_MAX_MODEL_LEN` (default `4096`).

**Unmeasured, benchmark before adopting:** tensor parallel 4 for a 7B model adds all-reduce overhead on 16 GB GPUs.
Consider `LLM_TENSOR_PARALLEL_SIZE=2` (two replicas) or four independent single-GPU replicas, combined with
quantization so the weights and KV cache fit in 16 GB.

### Speculative decoding (optional, off by default)

`LLM_SPECULATIVE_METHOD=none|ngram|draft`, `LLM_SPECULATIVE_TOKENS` (5), `LLM_SPECULATIVE_NGRAM_MAX` (4),
`LLM_SPECULATIVE_DRAFT_MODEL` (required for `draft`). Ignored on the Ollama backend. If the engine fails to start with
speculation enabled, it logs the error and retries once without it.

- `ngram` (prompt lookup) suits RAG because answers often copy spans of the retrieved context.
- The speedup depends on the acceptance rate and shrinks at large batch sizes.
- Speculative decoding does not change the output distribution.
- Compatibility with Outlines guided decoding is version-dependent: verify quiz and flashcard generation before enabling.

## Security

Never share your `.env` or application logs. Copy `.env.example` to `.env` and fill in real values locally. If a `.env`
or logs were ever shared, rotate the SMTP, JWT and database credentials.

## RAG Evaluation with RAGAS

Automatically evaluates faithfulness, answer_relevancy, context_precision, context_recall,
and factual_correctness, and measures retrieval and generation latency on a dedicated question set.

```bash
# 1. Create backend-ai/eval/eval_set.jsonl from eval_set.example.jsonl
#    (question, ground_truth, document_id = UUID of an uploaded document)
# 2. Run inside the backend container (Ollama + Qdrant must be running)
docker compose exec backend-ai python -m app.rag.evaluation eval/eval_set.jsonl --tag hybrid
docker compose exec backend-ai python -m app.rag.evaluation eval/eval_set.jsonl --alpha 1.0 --tag dense-only
docker compose exec backend-ai python -m app.rag.evaluation eval/eval_set.jsonl --no-rerank --tag no-rerank
```

JSON and CSV reports are stored in `backend-ai/eval_results/`. The default judge is the
currently used Ollama model. A stronger model can be selected with `RAGAS_JUDGE_MODEL`,
or with `RAGAS_JUDGE_PROVIDER=openai` and `RAGAS_JUDGE_BASE_URL` for an
OpenAI-compatible server. A 3B model used as the judge commonly produces failed
entries and less reliable scores.


## Extended Learning Features

| Feature | Interface | API | Notes |
|---|---|---|---|
| Post-answer verification and confidence | Badge below the chat answer | `confidence`, `confidence_label`, and `unsupported_claims` fields in `/api/chat/query[/stream]` | Heuristic groundedness check (no additional LLM call); disable with `VERIFICATION_ENABLED=false` |
| Exam review mode | Exam Review | `/api/exams/*` | Exams generated from outlines, **server-side grading**, weak-topic reports (Beta smoothing and Wilson interval) |
| Lecturer mode | Lecturer | `/api/lecturer/*` | Question bank and rubrics, exam paper assembly with difficulty levels, Word/Markdown export, and rubric-based review suggestions (AI suggestions only) |
| Speaking practice | Speaking Practice | `/api/speech/*` | Whisper speech recognition (faster-whisper), WER comparison with reference sentences, and speed/pause/clarity analysis; browser TTS for listening samples |

Optional speech configuration: `pip install faster-whisper`, `STT_ENABLED=true`,
`WHISPER_MODEL=small|medium|large-v3`, and `WHISPER_DEVICE=auto|cpu|cuda`.
The model is downloaded the first time it is used. If the library is missing,
`/api/speech/*` returns 503 with setup instructions. Recording requires HTTPS or
`localhost`. Recordings are processed in memory and are not saved.

The new tables (`exams`, `exam_questions`, `exam_attempts`, `question_bank_items`,
and `exam_papers`) are created automatically at startup. If `AUTO_MIGRATE_SCHEMA`
is disabled, run `scripts/migrations/005_exam_lecturer.sql`.
