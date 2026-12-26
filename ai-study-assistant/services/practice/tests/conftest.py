import os

# Refused at once instead of waiting for the names of the Compose services to be looked up.
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:1/0")
os.environ.setdefault("OLLAMA_BASE_URL", "http://127.0.0.1:1")

from tests.practice_fixtures import practice  # noqa: E402,F401
