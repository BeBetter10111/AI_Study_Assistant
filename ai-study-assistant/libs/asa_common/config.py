"""Settings every service has, and one shared handle to the settings of the running service.

A service subclasses ``CommonSettings`` in its own ``app/config.py`` and registers the instance:

    class Settings(CommonSettings): ...
    settings = configure(Settings())

Modules of this package import ``settings`` from here. It forwards to the registered instance, so a value set (or
monkeypatched) on the service's settings is the value this package sees.
"""
from typing import Any

from pydantic_settings import BaseSettings


class CommonSettings(BaseSettings):
    app_env: str = "production"
    allowed_origins: str = "http://localhost:5173"
    redis_url: str = "redis://redis:6379/0"

    # Private APIs of the other services. Each one accepts only its own token.
    identity_url: str = "http://identity:8000"
    identity_token: str = ""
    study_url: str = "http://study:8000"
    study_token: str = ""
    learning_url: str = "http://learning:8000"
    learning_token: str = ""
    internal_timeout_s: float = 10.0

    # Document index: private API and signed queue messages (asa_common/index_queue.py).
    index_service_url: str = "http://document-index:8000"
    index_service_token: str = ""
    # Must exceed the longest time a prefetched task can wait, or Redis re-delivers it (duplicate runs).
    celery_visibility_timeout_s: int = 12 * 3600

    # Events between services (Redis Streams, asa_common/events.py).
    events_stream: str = "asa:events:v1"
    events_signing_key: str = ""
    events_poll_interval_s: float = 2.0

    # LLM server, always over HTTP: "ollama", or "vllm" (`vllm serve`, OpenAI-compatible API).
    llm_backend: str = "ollama"
    ollama_base_url: str = "http://host.docker.internal:11434"
    ollama_model_name: str = "qwen2.5:7b"
    ollama_num_ctx: int = 8192
    ollama_timeout_s: float = 300.0
    vllm_base_url: str = "http://vllm:8000/v1"
    vllm_api_key: str = "not-needed"
    llm_model_name: str = "Qwen/Qwen2.5-7B-Instruct"
    llm_timeout_s: float = 300.0

    # Vision-language model (page images, photos of tests).
    vlm_provider: str = "ollama"            # "ollama" | "openai" (any OpenAI-compatible server, e.g. vLLM)
    vlm_base_url: str = ""                  # empty -> OLLAMA_BASE_URL (ollama) / https://api.openai.com (openai)
    vlm_model: str = "qwen2.5vl:7b"
    vlm_api_key: str = "not-needed"
    vlm_timeout_s: float = 180.0
    vlm_num_ctx: int = 8192                 # Ollama context: a 150-dpi page image alone is ~3k tokens

    # Heavy requests running at once: per user, and LLM calls of THIS service (0 = unlimited). The LLM server is
    # shared, so the services' MAX_CONCURRENT_GENERATIONS add up (docker-compose.yml splits the budget).
    max_concurrent_requests_per_user: int = 2
    max_concurrent_generations: int = 2
    max_concurrent_uploads: int = 3
    upload_slot_wait_s: float = 30.0

    # SSE: send a comment when nothing has been produced for this long (proxies cut idle connections).
    sse_heartbeat_s: float = 15.0

    class Config:
        env_file = ".env"
        extra = "ignore"


_current: Any = None


def configure(instance: CommonSettings) -> Any:
    global _current
    _current = instance
    return instance


class _Handle:
    def _target(self) -> Any:
        global _current
        if _current is None:
            _current = CommonSettings()
        return _current

    def __getattr__(self, name: str) -> Any:
        return getattr(self._target(), name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self._target(), name, value)


settings: Any = _Handle()
