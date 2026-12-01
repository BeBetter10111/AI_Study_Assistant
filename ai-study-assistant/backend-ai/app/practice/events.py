"""Realtime events (verdict, reward, badges) via Redis pub/sub -> WebSocket.

The worker publishes (sync), the API subscribes (async) and pushes to the browser. If Redis fails only "realtime" is lost:
the frontend still polls ``GET /api/practice/submissions/{id}`` as a fallback, and the result is in the DB.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict

from app.config import settings

logger = logging.getLogger(__name__)

_sync_client = None


def channel_for(user_id: Any) -> str:
    return f"{settings.practice_events_prefix}{user_id}"


def publish(user_id: Any, event: Dict) -> None:
    global _sync_client
    try:
        if _sync_client is None:
            import redis

            _sync_client = redis.Redis.from_url(settings.redis_url, socket_timeout=1.0, socket_connect_timeout=1.0)
        _sync_client.publish(channel_for(user_id), json.dumps(event, ensure_ascii=False, default=str))
    except Exception:  # noqa: BLE001 - realtime is best-effort
        logger.warning("Could not publish practice event", exc_info=True)
