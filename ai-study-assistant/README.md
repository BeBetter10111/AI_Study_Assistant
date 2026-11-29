# AI Study Assistant

Trợ lý học tập thông minh — RAG-based Q&A, tự động tạo quiz/flashcard, và
cá nhân hóa lộ trình học bằng Reinforcement Learning.

## Kiến trúc

- **frontend/** — ReactJS (Tailwind CSS)
- **backend-ai/** — FastAPI + AI Engine (RAG, RL) + Celery worker
- **postgres** — dữ liệu quan hệ (users, quiz, lịch sử làm bài)
- **qdrant** — vector store cho RAG
- **minio** — lưu trữ file tài liệu gốc
- **redis + celery** — xử lý bất đồng bộ (ingest tài liệu, chấm điểm nền)
- **judge** — sandbox nsjail chạy code bài nộp (mạng nội bộ `judge_net`, không ra Internet)
- **practice-worker** — Celery queue `practice`: chấm bài, chẩn đoán lỗi, cộng streak/xu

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

## Phòng luyện code của CLB

Tự chấm bài Python trong sandbox, chẩn đoán lỗi + gợi ý 3 bậc, streak / xu / huy hiệu, và pipeline multi-agent
soạn đề. Mọi thứ liên quan đến điểm là code tất định; LLM chỉ diễn đạt gợi ý và soạn nháp đề.

```
Trình duyệt ──POST /api/practice/problems/{slug}/submissions──► backend-ai ──Celery (queue practice)──► practice-worker
     ▲                                                                                          │ HTTP + token
     └──── WebSocket /api/practice/ws ◄── Redis pub/sub ◄── verdict, xu, huy hiệu ◄──────────────┤
                                                                                     judge (nsjail, judge_net)
```

### Thiết lập

1. Thêm vào `.env`:

   ```bash
   JUDGE_TOKEN=<openssl rand -hex 32>   # bắt buộc; backend và judge dùng chung
   JUDGE_URL=http://judge:8080
   JUDGE_MODE=http                       # "local" = chạy không sandbox, chỉ để thử trên máy dev
   # Tuỳ chọn: PRACTICE_DAILY_COIN_CAP=100, PRACTICE_WORKER_CONCURRENCY=4, JUDGE_MAX_PARALLEL=4,
   #           PRACTICE_LLM_HINTS=true, PRACTICE_COUNTEREXAMPLE_RUNS=24
   ```

2. Khởi động và kiểm tra sandbox (container `judge` chạy `privileged` để nsjail tạo namespace):

   ```bash
   docker compose up -d --build
   docker compose exec judge python -m judge.selftest
   ```

3. Nạp đề mẫu và cấp quyền Ban CLB:

   ```bash
   docker compose exec practice-worker python -m scripts.seed_problems problems/ --publish
   docker compose exec backend-ai python -m scripts.set_role <email-hoặc-username> Admin
   ```

Database cũ được tự nâng cấp khi backend khởi động (`AUTO_MIGRATE_SCHEMA`); nếu tắt, chạy
`backend-ai/scripts/migrations/004_practice.sql`.

### Luật thưởng

- Chỉ **lần AC đầu tiên** của mỗi bài được thưởng: easy 10 · medium 20 · hard 40 xu, nhân 100/75/50/25% theo số
  bậc gợi ý đã mở, tối đa `PRACTICE_DAILY_COIN_CAP` xu giải bài mỗi ngày.
- Streak tính theo giờ Việt Nam: ngày có ít nhất một bài giải mới. Mốc 3/7/14/30/60/100 ngày thưởng thêm xu.
- Bài nháp (Ban thử đề) và bài bị đánh dấu nghi gian lận không được thưởng.

### Soạn đề bằng AI (multi-agent)

Ban CLB vào **Quản trị đề → Soạn đề bằng AI**. Pipeline: Author → Reference solver → Test designer → *sandbox chạy
lời giải mẫu* → Independent solver (chỉ đọc đề) → *so kết quả trong sandbox*, lệch thì Arbiter phân xử → Reviewer.
Đề sinh ra luôn ở trạng thái **nháp**; nhật ký từng agent và mức đồng thuận được hiển thị để Ban duyệt.
Định dạng đề viết tay: `backend-ai/problems/README.md`.
