from asa_common.config import CommonSettings, configure


class Settings(CommonSettings):
    database_url: str = "postgresql+asyncpg://asa_study:asa_study@postgres:5432/asa_study"

    # Document index (its URL and token are in CommonSettings): one search re-ranks on a CPU.
    index_http_timeout_s: float = 25
    index_publish_interval_s: float = 2
    kg_enabled: bool = True       # knowledge-graph facts in answers, mind maps (built by the document index)
    # Open uploaded PDF / DOCX / PPTX before accepting them (asa_common/file_check.py): a damaged or cut-off file is
    # rejected at once instead of failing later in the index worker.
    upload_check_readable: bool = True

    minio_endpoint: str = "minio:9000"
    minio_root_user: str = "minioadmin"
    minio_root_password: str = "minioadmin"
    minio_bucket: str = "asa-documents"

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

    # --- Redis semantic cache
    semantic_cache_enabled: bool = True
    # Cosine-similarity threshold for treating two questions as the same. Higher = safer (fewer false matches).
    semantic_cache_threshold: float = 0.92
    semantic_cache_ttl_s: int = 24 * 3600
    semantic_cache_max_entries: int = 200     # Maximum per scope (user + document + intent + top_k).
    semantic_cache_timeout_s: float = 0.5     # If Redis is slow/unavailable, skip the cache; do NOT slow down chat.

    max_documents_per_user: int = 1000
    max_storage_per_user_mb: int = 3 * 1024
    # Each user can have at most this many conversations, and each conversation can have at most this many messages. Conversations that are empty for more than `empty_conversation_ttl_s` seconds will be purged automatically.
    max_conversations_per_user: int = 500
    max_messages_per_conversation: int = 500
    empty_conversation_ttl_s: int = 24 * 3600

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


settings = configure(Settings())
