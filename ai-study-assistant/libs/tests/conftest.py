import os

import pytest

os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:1/0")


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    """In-memory counters outlive a test."""
    from asa_common.rate_limiter import limiter

    limiter._fallback_storage.reset()
