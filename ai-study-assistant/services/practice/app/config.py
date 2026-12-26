from asa_common.config import CommonSettings, configure


class Settings(CommonSettings):
    database_url: str = "postgresql+asyncpg://asa_practice:asa_practice@postgres:5432/asa_practice"
    max_concurrent_generations: int = 1

    # The isolated judge container (nsjail): the only place where submitted code runs.
    judge_url: str = "http://judge:8080"
    judge_token: str = ""
    judge_timeout_s: float = 120.0
    # Celery queue for judging (the `practice-worker` service).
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
    # Ground hints (levels 1-2) in the learner's own uploaded course material (searched by the study service).
    practice_material_hints: bool = True
    # Minimum dense cosine similarity for a passage to be cited (the fused hybrid score is per-query normalised).
    practice_material_min_similarity: float = 0.45
    # Problem-authoring pipeline (multi-agent): max attempts at fixing a reference solution that disagrees.
    authoring_max_repair_rounds: int = 2
    authoring_max_jobs_per_request: int = 5
    # Redis pub/sub channel prefix for live verdict events (WebSocket).
    practice_events_prefix: str = "practice:user:"


settings = configure(Settings())
