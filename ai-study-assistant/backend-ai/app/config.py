from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://asa:asa_password@postgres:5432/asa_db"
    index_jobs_enabled: bool = False
    index_relay_enabled: bool = False
    index_service_url: str = ""
    index_service_token: str = ""
    index_database_url: str = ""
    index_http_timeout_s: float = 25
    index_read_concurrency: int = 4
    index_soft_timeout_s: int = 2400
    index_hard_timeout_s: int = 2460
    index_publish_interval_s: float = 2
    qdrant_url: str = "http://qdrant:6333"
    qdrant_collection: str = "asa_documents"
    # The client default (5 s) is too short while the worker saturates the CPU during ingestion -> upserts timed out.
    qdrant_timeout_s: int = 60
    qdrant_upsert_batch_size: int = 64
    # Must exceed the longest time a prefetched ingestion task can wait, or Redis re-delivers it (duplicate runs).
    celery_visibility_timeout_s: int = 12 * 3600
    # Open uploaded PDF / DOCX / PPTX before accepting them (app/rag/file_check.py): a damaged or cut-off file is
    # rejected at once instead of failing later in the worker.
    upload_check_readable: bool = True

    minio_endpoint: str = "minio:9000"
    minio_root_user: str = "minioadmin"
    minio_root_password: str = "minioadmin"
    minio_bucket: str = "asa-documents"

    redis_url: str = "redis://redis:6379/0"
    auto_migrate_schema: bool = True

    llm_backend: str = "vllm"
    llm_model_name: str = "change-me"
    llm_tensor_parallel_size: int = 4
    gpu_memory_utilization: float = 0.85
    llm_max_model_len: int = 8192
    llm_quantization: str = ""
    llm_dtype: str = "auto"
    llm_speculative_method: str = "none"
    llm_speculative_tokens: int = 5
    llm_speculative_ngram_max: int = 16
    llm_speculative_draft_model: str = ""

    # Knowledge graph / GraphRAG
    kg_enabled: bool = True
    kg_use_llm: bool = False
    kg_backend: str = "postgres"
    kg_hops: int = 1
    kg_max_facts: int = 12
    kg_max_chunks_per_doc: int = 20
    kg_batch_size: int = 4
    neo4j_uri: str = ""
    neo4j_user: str = "neo4j"
    neo4j_password: str = ""

    ollama_base_url: str = "http://host.docker.internal:11434"
    ollama_model_name: str = "qwen2.5:7b"
    ollama_num_ctx: int = 8192
    ollama_timeout_s: float = 300.0
    # Passages sent to the LLM when generating quiz questions. Fewer = faster on CPU-only machines.
    quiz_context_chunks: int = 4

    max_response_latency_ms: int = 800  # Kept for compatibility; total latency is only logged (info) now.
    max_ttft_ms: int = 2000  # Time-to-first-token target on /query/stream; a warning is logged above it.

    # --- Post-generation verification (groundedness check + confidence badge), see app/rag/verification.py ---
    verification_enabled: bool = True
    verification_use_embeddings: bool = True      # False -> lexical evidence only (fastest)
    verification_threshold: float = 0.5           # tau when embeddings are used (0.5*cos + 0.5*lexical)
    verification_lexical_threshold: float = 0.4   # tau in lexical-only mode
    verification_max_claims: int = 20

    # --- Child mode: homework coach (app/kids/homework.py) ---
    kid_auto_cite: bool = True            # add the [n] a textbook answer forgot, from the passage that supports it
    kid_homework_enabled: bool = True     # False -> school learners get direct answers to exercises
    kid_homework_hints: int = 3           # hint levels before the worked solution is shown
    kid_hint_max_tokens: int = 200        # LLM output cap for a homework hint / answer check (4 short sentences)
    kid_solution_max_tokens: int = 400    # LLM output cap for the worked solution (up to 6 steps)
    kid_instant_math_hints: bool = True   # "5 + 3"-style sums: hints written by code (instant) instead of the LLM
    kid_instant_first_hint: bool = True   # word problems: hint 1 is a fixed "read the problem" question (instant)
    # Practice banks (app/kids/elo.py): draw the learner's ability (Thompson sampling) instead of using the estimate.
    # Off: on simulated children the plain estimate chose better questions (scripts/thompson_sim.py).
    kid_thompson_enabled: bool = False
    # Family accounts (app/kids/family.py)
    kid_utc_offset_hours: int = 7         # a child's "day" for the daily limit and reports (Vietnam: UTC+7)
    kid_heartbeat_s: int = 60             # the kids screen reports "still open" this often; each beat = this much time
    family_max_children: int = 6
    family_device_days: int = 365         # how long a family device stays set up (avatar + PIN sign-in)
    kid_pin_max_failures: int = 5         # wrong PINs in a row before the child profile is locked for a while
    kid_pin_lock_minutes: int = 10
    # Primary-school classes (app/school)
    school_class_max_students: int = 45
    school_ai_blueprint_max_tries: int = 3    # AI blueprints per test; after that the teacher writes it
    # Tests done on paper (app/school/photo.py); the model is the VLM_* one below.
    school_photo_timeout_s: float = 900.0     # per photo, in the background: a CPU needs minutes
    school_photo_retention_days: int = 30     # photos are deleted this long after the teacher's decision

    # --- Exam-prep mode and lecturer mode ---
    max_exams_per_user: int = 100
    max_bank_items_per_user: int = 2000
    exam_max_questions: int = 40
    exam_max_topics: int = 12
    exam_weak_threshold: float = 0.6        # smoothed topic accuracy below this => "weak"
    exam_weak_min_questions: int = 3        # need at least this many answered questions before judging a topic

    # --- Speaking practice (Whisper speech-to-text) ---
    stt_enabled: bool = True
    stt_backend: str = "faster-whisper"     # only faster-whisper (CTranslate2) is implemented
    whisper_model: str = "small"            # tiny | base | small | medium | large-v3
    whisper_device: str = "auto"            # auto | cpu | cuda
    whisper_compute_type: str = "int8"
    stt_max_audio_mb: int = 10
    stt_max_audio_seconds: int = 120

    jwt_secret: str = "change-me"
    app_env: str = "production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24

    # Password reset (forgot-password flow)
    password_reset_expire_minutes: int = 15       # lifetime of the emailed code
    password_reset_session_minutes: int = 10      # lifetime of the reset session after the code is verified
    password_reset_resend_cooldown_s: int = 60    # min gap between two code requests for one account
    password_reset_max_attempts: int = 5          # wrong-code attempts before the code is burned

    # SMTP (leave SMTP_HOST empty in dev: the code is written to the backend log instead)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""            
    smtp_use_starttls: bool = True  
    smtp_use_ssl: bool = False      

    # RAG retrieval tuning
    # Candidates fetched PER LEG (dense and BM25) before fusion.
    rag_fetch_k: int = 20
    # Weight of the dense leg in the RRF fusion: 1.0 = pure dense, 0.0 = pure BM25.
    rag_hybrid_alpha: float = 0.7
    # RRF constant (higher = flatter contribution of lower ranks).
    rag_rrf_k: int = 60
    # Index/search word bigrams in the BM25 leg (helps multi-syllable Vietnamese words).
    # Changing this requires re-ingesting documents.
    rag_sparse_bigrams: bool = True
    # Set to false to skip the cross-encoder re-ranker (faster but lower quality).
    rag_rerank_enabled: bool = True
    # Multilingual cross-encoder (covers Vietnamese); ms-marco models are English-only.
    rag_reranker_model: str = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
    # How many fused candidates are sent to the cross-encoder.
    rag_rerank_top_n: int = 20
    # Final score = w * rerank + (1 - w) * fusion (both min-max normalised).
    rag_rerank_weight: float = 0.7

    # --- Model embedding / re-ranker: ONNX Runtime INT8 
    rag_embedding_model: str = "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"
    rag_onnx_enabled: bool = True
    rag_onnx_dir: str = "models/onnx"         # Relative to /app; stored in the ./backend-ai volume.
    rag_onnx_precision: str = "int8"          # "int8" (faster, smaller) or "fp32" (unquantized ONNX).
    rag_onnx_threads: int = 0                 # 0 = let ONNX Runtime choose based on the number of CPU cores.
    # LRU cache for query embeddings (repeated questions do not need to be recomputed).
    rag_query_embed_cache_size: int = 256

    # --- Redis semantic cache
    semantic_cache_enabled: bool = True
    # Cosine-similarity threshold for treating two questions as the same. Higher = safer (fewer false matches).
    semantic_cache_threshold: float = 0.92
    semantic_cache_ttl_s: int = 24 * 3600
    semantic_cache_max_entries: int = 200     # Maximum per scope (user + document + intent + top_k).
    semantic_cache_timeout_s: float = 0.5     # If Redis is slow/unavailable, skip the cache; do NOT slow down chat.
    # SSE heartbeat interval (seconds) while waiting for the first token, to prevent proxies from closing an idle connection.
    sse_heartbeat_s: float = 15.0

    # --- Load limits / abuse prevention
    # Maximum concurrent Q&A requests per user (exceeding this returns 429). Each stream holds one thread.
    max_concurrent_requests_per_user: int = 2
    # Maximum concurrent LLM calls across the backend (chat, quiz, etc.). When exceeded, report "busy" instead of queuing
    # indefinitely, exhausting the thread pool (default 40) and blocking logins. 0 = unlimited.
    max_concurrent_generations: int = 4
    # Upload: concurrent MinIO writes, maximum wait time for a slot, and per-user limits.
    max_concurrent_uploads: int = 3
    upload_slot_wait_s: float = 30.0
    max_documents_per_user: int = 1000
    max_storage_per_user_mb: int = 3 * 1024
    # Login: after this many FAILED attempts in the window, soft-lock the account — allow at most one attempt
    # every `login_soft_lock_interval_s` seconds (from any IP). A successful login clears the counter. 0 = disabled.
    login_fail_threshold: int = 8
    login_fail_window_s: int = 900
    login_soft_lock_interval_s: int = 15
    #Each user can have at most this many conversations, and each conversation can have at most this many messages. Conversations that are empty for more than `empty_conversation_ttl_s` seconds will be purged automatically.
    max_conversations_per_user: int = 500
    max_messages_per_conversation: int = 500
    empty_conversation_ttl_s: int = 24 * 3600

    allowed_origins: str = "http://localhost:5173"

    # ===================== Multi-domain extensions (all optional) =====================
    # --- STEM: formula-aware PDF extraction (Markdown + LaTeX) ---
    # "none" (PyMuPDF text, current behaviour) | "marker" | "nougat" | "vlm".
    stem_extraction_backend: str = "none"
    # Pages whose math score is >= this threshold are sent to the extractor (0..1).
    stem_math_score_threshold: float = 0.15
    # Send EVERY page to the extractor (slow); otherwise only math-looking pages.
    stem_extract_all_pages: bool = False
    # Vision-language model used by the "vlm" backend.
    vlm_provider: str = "ollama"            # "ollama" | "openai" (any OpenAI-compatible server, e.g. vLLM)
    vlm_base_url: str = ""                  # empty -> OLLAMA_BASE_URL (ollama) / https://api.openai.com (openai)
    vlm_model: str = "qwen2.5vl:7b"
    vlm_api_key: str = "not-needed"
    vlm_timeout_s: float = 180.0
    vlm_max_pages: int = 60                 # cap per document (cost / latency guard)
    vlm_dpi: int = 150
    vlm_num_ctx: int = 8192                 # Ollama context: a 150-dpi page image alone is ~3k tokens
    # "vlm" backend only: also send pages with pictures/diagrams (not only math pages) so the model
    # describes the figures ("[Hình: ...]") — essential for textbooks/worksheets ("Quan sát hình bên...").
    stem_include_image_pages: bool = True
    # A page counts as "has a figure" when its images cover at least this share of the page (0..1).
    stem_image_area_threshold: float = 0.05
    nougat_cmd: str = "nougat"
    nougat_timeout_s: float = 900.0

    # --- Law / administration: hierarchical chunking (Part > Chapter > Section > Article > Clause) ---
    legal_chunking_mode: str = "auto"       # "auto" (detect) | "on" | "off"
    legal_min_articles: int = 3             # auto-detect: minimum number of "Điều N." (Article N.) headings
    # At query time, pull sibling clauses of every retrieved article (keeps exceptions/conditions).
    rag_legal_expand_article: bool = True
    rag_legal_expand_max_chunks: int = 6    # extra chunks added per answer (token budget guard)
    rag_library_expand_next_chunks: int = 2  # textbooks: add the next chunk of the best hits (0 = off)

    # --- Medicine / life sciences: entity linking & query expansion ---
    query_expansion_enabled: bool = True
    query_expansion_max_terms: int = 8
    medical_lexicon_paths: str = ""         # comma-separated extra JSON/CSV lexicons (e.g. converted MeSH)
    umls_api_key: str = ""                  # optional UMLS UTS key; empty = lexicon only
    umls_timeout_s: float = 2.0

    # --- Agentic router & tools ---
    router_enabled: bool = True
    router_llm_enabled: bool = False        # one extra structured-output LLM call for ambiguous questions
    math_tool_enabled: bool = True
    math_tool_timeout_s: float = 3.0
    language_tool_enabled: bool = True
    languagetool_url: str = ""              # e.g. http://languagetool:8010 ; empty -> LLM-based correction

    # RAGAS evaluation 
    # Judge LLM: "ollama" (default, reuses OLLAMA_BASE_URL) or "openai" (any
    # OpenAI-compatible server: vLLM, OpenAI, ...).  A judge stronger than the
    # model being evaluated gives far more trustworthy scores.
    ragas_judge_provider: str = "ollama"
    ragas_judge_model: str = ""          # empty -> OLLAMA_MODEL_NAME
    ragas_judge_base_url: str = ""       # empty -> OLLAMA_BASE_URL (ollama) / OpenAI default (openai)
    ragas_judge_api_key: str = "not-needed"
    ragas_max_workers: int = 1           # parallel judge jobs; a local GPU runs one at a time anyway
    ragas_timeout_s: float = 1800.0      # per job (one metric on one row): context_precision makes one judge
                                         # call per retrieved passage, so 600 s timed out on a local 7B model
    ragas_output_dir: str = "eval_results"
    # Periodic runs (`ragas-eval` compose service, app/rag/eval_scheduler.py). Paths are relative to /app.
    ragas_schedule_hour: int = 2         # daily at this hour (RAGAS_SCHEDULE_TZ); -1 -> every INTERVAL_H hours
    ragas_schedule_interval_h: float = 24.0
    ragas_schedule_tz: str = "Asia/Ho_Chi_Minh"
    ragas_run_on_start: bool = False     # also run once when the service starts
    ragas_job_timeout_h: float = 6.0     # a run taking longer is killed
    ragas_eval_set: str = "eval/eval_set.jsonl"            # empty -> skip the general RAG evaluation
    ragas_eval_args: str = ""                              # extra CLI flags, e.g. "--limit 50"
    ragas_kids_eval_set: str = "eval/eval_set_cap1.jsonl"  # empty -> skip the child-mode evaluation
    ragas_kids_eval_args: str = "--age-judge"

    # --- Practice room (code judge, hints, streak, RL level) -------------------------------------------------
    # "http": call the isolated judge container (nsjail). "local": run code in-process with rlimits only —
    # NOT isolated, refused when APP_ENV=production; meant for tests and quick local experiments.
    judge_mode: str = "http"
    judge_url: str = "http://judge:8080"
    judge_token: str = ""
    judge_timeout_s: float = 120.0
    # Celery queue for judging / problem generation (served by the `practice-worker` service), separate from
    # document ingestion so a long PDF never delays a verdict.
    practice_queue: str = "practice"
    # Calendar used for streaks. Vietnam has no DST, so a fixed offset is exact.
    practice_utc_offset_hours: int = 7
    practice_max_pending_submissions: int = 2
    practice_max_code_bytes: int = 64 * 1024
    # Differential testing against the reference solution to find the smallest failing input (hint level 3).
    practice_counterexample_runs: int = 40
    # Use the LLM to phrase hints. When false or when the LLM fails, deterministic templates are used.
    practice_llm_hints: bool = True
    practice_hint_max_tokens: int = 320
    # Ground hints (levels 1-2) in the learner's own uploaded course material (RAG over their documents).
    practice_material_hints: bool = True
    # Minimum dense cosine similarity for a passage to be cited (the fused hybrid score is per-query normalised).
    practice_material_min_similarity: float = 0.45
    # Problem-authoring pipeline (multi-agent): max attempts at fixing a reference solution that disagrees.
    authoring_max_repair_rounds: int = 2
    authoring_max_jobs_per_request: int = 5
    # Redis pub/sub channel prefix for live verdict events (WebSocket).
    practice_events_prefix: str = "practice:user:"

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
