# Grade 6 Math demo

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

2. In **Textbook library**, upload the original sample [Toán lớp 6 — Phân số bằng nhau](../backend-ai/eval/toan-lop-6-phan-so.md).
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

## Verification and measurements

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
| Code practice | With the sample problems seeded as described in [code practice setup](code-practice.md#setup), submit a known solution and time the transition from submission to `running` and the final verdict. Use the WebSocket updates or poll the submission endpoint at a fixed interval. Record the sandbox execution time separately from the end-to-end time. |

In the local verification run, Ollama 0.40.21 with `qwen2.5:7b` produced the correct cross-multiplication rule with
`[1]`. The single request used the grade 6 chat prompt and one 609-character passage from the sample, loaded the model
on an AMD Ryzen 5 7430U CPU, and generated 61 tokens. The first token arrived after 71.8 seconds. Inference and the
output safety check took 89.5 seconds in total. The passage was supplied directly to the prompt. Docker Desktop's
engine returned HTTP 500 for `docker compose ps`, leaving the full stack run and ingestion and judge timings pending.

Use these measurements to decide whether inference, ingestion or the practice judge needs independent scaling or release.
The current stack uses FastAPI and the existing workers for these flows.
