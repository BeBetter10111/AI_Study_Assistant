# AI Study Assistant

Trợ lý học tập thông minh — RAG-based Q&A, tự động tạo quiz/flashcard, luyện code có AI chẩn đoán lỗi, và
cá nhân hóa lộ trình học bằng Reinforcement Learning.

Một lõi AI dùng chung cho mọi chế độ học:

| Lõi | Hỏi đáp / Quiz / Flashcard | Luyện code |
|---|---|---|
| **RAG** trên tài liệu của người học | trả lời, sinh câu hỏi có trích dẫn | gợi ý bậc 1–2 trích đúng đoạn giáo trình liên quan tới lỗi |
| **LLM** cục bộ (Qwen, vLLM/Ollama) | trả lời, sinh quiz (structured output) | diễn đạt gợi ý; pipeline multi-agent soạn đề |
| **RL** điều chỉnh độ khó | độ khó quiz | trình độ luyện code + chọn bài tiếp theo |
| **Grounded** (không web search) | chỉ dựa trên tài liệu | chỉ dựa trên kết quả chấm thật + tài liệu |

## Kiến trúc

- **frontend/** — ReactJS (Tailwind CSS)
- **backend-ai/** — FastAPI + AI Engine (RAG, RL) + Celery worker
- **postgres** — dữ liệu quan hệ (users, quiz, lịch sử làm bài)
- **qdrant** — vector store cho RAG
- **minio** — lưu trữ file tài liệu gốc
- **redis + celery** — xử lý bất đồng bộ (ingest tài liệu, chấm điểm nền)
- **judge** — sandbox nsjail chạy code bài nộp (mạng nội bộ `judge_net`, không ra Internet)
- **practice-worker** — Celery queue `practice`: chấm bài, chẩn đoán lỗi, cập nhật streak + trình độ (RL)

## Chạy dự án

```bash
cp .env .env.local   # Edit with your actual values.
docker compose up --build
```

- Backend: http://localhost:8000
- Frontend: http://localhost:5173
- Qdrant dashboard: http://localhost:6333/dashboard
- MinIO console: http://localhost:9001

## Ràng buộc chính

- Thời gian phản hồi mỗi truy vấn ≤ 800ms
- Không dùng web search tự do (chống hallucination — Grounded RAG only)
- Suy luận LLM phân tán trên 4 lõi GPU NVIDIA A16 độc lập, không tràn VRAM
- Toàn bộ kiến trúc đóng gói bằng Docker

## Đánh giá RAG bằng RAGAS

Tự động chấm faithfulness, answer_relevancy, context_precision, context_recall
(+ factual_correctness) và đo latency retrieval/generation trên bộ câu hỏi riêng.

```bash
# 1. Create backend-ai/eval/eval_set.jsonl from eval_set.example.jsonl
#    (question, ground_truth, document_id = UUID of an uploaded document)
# 2. Run inside the backend container (Ollama + Qdrant must be running)
docker compose exec backend-ai python -m app.rag.evaluation eval/eval_set.jsonl --tag hybrid
docker compose exec backend-ai python -m app.rag.evaluation eval/eval_set.jsonl --alpha 1.0 --tag dense-only
docker compose exec backend-ai python -m app.rag.evaluation eval/eval_set.jsonl --no-rerank --tag no-rerank
```

Báo cáo JSON + CSV nằm ở `backend-ai/eval_results/`. Judge mặc định là model Ollama
đang dùng; nên dùng model mạnh hơn bằng `RAGAS_JUDGE_MODEL` (hoặc
`RAGAS_JUDGE_PROVIDER=openai` + `RAGAS_JUDGE_BASE_URL` cho server tương thích OpenAI).
Model 3B làm judge thường cho nhiều dòng `failed` và điểm kém tin cậy.

## Luyện code

Chấm bài Python trong sandbox, chẩn đoán lỗi tất định + gợi ý 3 bậc, trình độ do RL điều chỉnh, streak/huy hiệu,
và pipeline multi-agent soạn đề. Mọi kết luận đúng/sai là code tất định chạy trong sandbox; LLM chỉ diễn đạt gợi ý
và soạn nháp đề.

```
Trình duyệt ──POST /api/practice/problems/{slug}/submissions──► backend-ai ──Celery (queue practice)──► practice-worker
     ▲                                                                                          │ HTTP + token
     └──── WebSocket /api/practice/ws ◄── Redis pub/sub ◄── verdict, streak, trình độ ◄──────────┤
                                                                                     judge (nsjail, judge_net)
```

- **Gợi ý bậc 1–2** tìm trong tài liệu người học đã upload (hybrid search, chỉ tài liệu của chính họ) đoạn nói về
  khái niệm đứng sau lỗi (đệ quy, độ phức tạp, đọc dữ liệu...) và trích dẫn ngay dưới gợi ý. Chỉ trích đoạn có độ
  tương đồng cosine >= `PRACTICE_MATERIAL_MIN_SIMILARITY` (mặc định 0.45). **Bậc 3** là phản ví dụ nhỏ nhất, tìm
  bằng cách chạy song song với lời giải mẫu.
- **Trình độ (RL)**: cùng chính sách với quiz (`app/rl/agent.next_index`), tín hiệu riêng cho code
  (`app/rl/reward.compute_practice_reward`): giải được với ít lần sai và ít gợi ý => lên bậc; sai 3 lần chưa giải
  => xuống bậc. Chỉ đổi bậc khi bằng chứng đúng chiều (giải bài dễ hơn không lên, kẹt bài khó hơn không xuống).
  `GET /api/practice/me/level` trả trình độ và bài nên làm tiếp theo.
- **Streak + huy hiệu** tính theo giờ Việt Nam, chỉ lần AC đầu tiên của mỗi bài; đề nháp không tính.

### Thiết lập

1. Thêm vào `.env`:

   ```bash
   JUDGE_TOKEN=<openssl rand -hex 32>   # bắt buộc; backend và judge dùng chung
   JUDGE_URL=http://judge:8080
   JUDGE_MODE=http                       # "local" = chạy không sandbox, chỉ để thử trên máy dev
   # Tuỳ chọn: PRACTICE_MATERIAL_MIN_SIMILARITY=0.45, PRACTICE_WORKER_CONCURRENCY=4, JUDGE_MAX_PARALLEL=4,
   #           PRACTICE_LLM_HINTS=true, PRACTICE_COUNTEREXAMPLE_RUNS=40
   ```

2. Khởi động và kiểm tra sandbox (container `judge` chạy `privileged` để nsjail tạo namespace):

   ```bash
   docker compose up -d --build
   docker compose exec judge python -m judge.selftest
   ```

3. Nạp đề mẫu và cấp quyền quản trị:

   ```bash
   docker compose exec practice-worker python -m scripts.seed_problems problems/ --publish
   docker compose exec backend-ai python -m scripts.set_role <email-hoặc-username> Admin
   ```

Database cũ được tự nâng cấp khi backend khởi động (`AUTO_MIGRATE_SCHEMA`); nếu tắt, chạy
`backend-ai/scripts/migrations/004_practice.sql` rồi `005_practice_ai.sql`.

### Soạn đề bằng AI (multi-agent)

Quản trị viên vào **Quản trị đề → Soạn đề bằng AI**. Pipeline: Author → Reference solver → Test designer → *sandbox chạy
lời giải mẫu* → Independent solver (chỉ đọc đề) → *so kết quả trong sandbox*, lệch thì Arbiter phân xử → Reviewer.
Đề sinh ra luôn ở trạng thái **nháp**; nhật ký từng agent và mức đồng thuận được hiển thị để quản trị viên duyệt.
Định dạng đề viết tay: `backend-ai/problems/README.md`.

### Triển khai

Workflow CD build và push thêm image `judge` (`backend-ai/Dockerfile.judge`), và sau mỗi lần deploy chạy
`docker compose exec -T judge python -m judge.selftest` — sandbox không cô lập đúng thì bản phát hành bị rollback.
Trên server, `docker-compose` cần trỏ service `judge` tới `ghcr.io/<owner>/<repo>/judge:${IMAGE_TAG}`.
