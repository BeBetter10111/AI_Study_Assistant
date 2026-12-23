# Evaluating RAG with RAGAS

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

## Periodic evaluation

The `ragas-eval` service runs both evaluations on a schedule (`app/rag/eval_scheduler.py`). It is opt-in:

```bash
docker compose --profile eval up -d --build          # or add eval to COMPOSE_PROFILES in .env
docker compose exec ragas-eval python -m app.rag.eval_scheduler --once   # run now
docker compose cp ragas-eval:/home/app/eval_results ./eval_results       # fetch the reports
```

By default it runs daily at 02:00 `Asia/Ho_Chi_Minh` (`RAGAS_SCHEDULE_HOUR`, `RAGAS_SCHEDULE_TZ`; `-1` switches to
every `RAGAS_SCHEDULE_INTERVAL_H` hours). Datasets are `RAGAS_EVAL_SET` and `RAGAS_KIDS_EVAL_SET`; a missing file is
skipped. Reports are kept in the `eval_results` volume.
