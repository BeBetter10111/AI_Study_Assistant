"""Save / read the Q&A conversation history (tables conversations, chat_messages).

Uses a SEPARATE, short-lived DB session (``coredb.async_session()``) instead of the request's session: the
``/query/stream`` endpoint writes messages from inside the streaming generator, by which time the request's session may already
have been closed by the dependency. Every function filters by ``owner_id``, so one user cannot read/write another's conversations.

Saving history must NOT break the chat: the write functions catch errors, log them and return False.
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import delete, exists, func, select, update

from app.core import database as coredb
from app.models.models import ChatMessage, Conversation

logger = logging.getLogger(__name__)

DEFAULT_TITLE = "New conversation"
TITLE_MAX = 60


def parse_uuid(value: Optional[str]) -> Optional[uuid.UUID]:
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError):
        return None


def make_title(question: str) -> str:
    text = " ".join(question.split())
    return text if len(text) <= TITLE_MAX else text[: TITLE_MAX - 1].rstrip() + "…"


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def get_owned(conversation_id: str, owner_id: str) -> Optional[Dict[str, Any]]:
    """Return {id, title, document_id, message_count} if the conversation belongs to the user, otherwise None."""
    cid, oid = parse_uuid(conversation_id), parse_uuid(owner_id)
    if cid is None or oid is None:
        return None
    async with coredb.async_session() as session:
        row = (await session.execute(
            select(Conversation.id, Conversation.title, Conversation.document_id)
            .where(Conversation.id == cid, Conversation.owner_id == oid)
        )).first()
        if row is None:
            return None
        count = (await session.execute(
            select(func.count(ChatMessage.id)).where(ChatMessage.conversation_id == cid)
        )).scalar_one()
    return {"id": row.id, "title": row.title, "document_id": row.document_id, "message_count": int(count)}


async def recent_history(conversation_id: str, owner_id: str, limit: int = 6) -> List[Dict[str, str]]:
    """The ``limit`` most recent messages (old -> new) as {role, content}; used to rewrite follow-up questions."""
    cid, oid = parse_uuid(conversation_id), parse_uuid(owner_id)
    if cid is None or oid is None:
        return []
    try:
        async with coredb.async_session() as session:
            rows = (await session.execute(
                select(ChatMessage.role, ChatMessage.content)
                .join(Conversation, Conversation.id == ChatMessage.conversation_id)
                .where(ChatMessage.conversation_id == cid, Conversation.owner_id == oid)
                .order_by(ChatMessage.created_at.desc())
                .limit(limit)
            )).all()
    except Exception:  # noqa: BLE001
        logger.exception("Could not load conversation history")
        return []
    return [{"role": r.role, "content": r.content} for r in reversed(rows)]


async def append_message(
    conversation_id: str,
    owner_id: str,
    role: str,
    content: str,
    *,
    citations: Optional[List[Dict[str, Any]]] = None,
    intent: Optional[str] = None,
    cached: bool = False,
    title_from: Optional[str] = None,
) -> bool:
    """Add a message; update ``updated_at`` and (if still empty) set the title from ``title_from``."""
    cid, oid = parse_uuid(conversation_id), parse_uuid(owner_id)
    if cid is None or oid is None:
        return False
    try:
        async with coredb.async_session() as session:
            conv = (await session.execute(
                select(Conversation).where(Conversation.id == cid, Conversation.owner_id == oid)
            )).scalar_one_or_none()
            if conv is None:
                return False
            session.add(ChatMessage(
                conversation_id=cid, role=role, content=content,
                citations_json=json.dumps(citations, ensure_ascii=False) if citations else None,
                intent=intent, cached=bool(cached), created_at=_now(),
            ))
            values: Dict[str, Any] = {"updated_at": _now()}
            if title_from and not (conv.title or "").strip():
                values["title"] = make_title(title_from)
            await session.execute(update(Conversation).where(Conversation.id == cid).values(**values))
            await session.commit()
        return True
    except Exception:  # noqa: BLE001 - Saving history must not break chat.
        logger.exception("Could not save chat message")
        return False


async def purge_stale_empty(session, ttl_s: int, owner_id=None) -> int:
    """Delete EMPTY conversations (never had a message) created more than ``ttl_s`` seconds ago. Returns the number of rows deleted.

    Empty conversations appear when a user opens a new chat but sends nothing (or the send fails before saving). They
    are hidden from the list so nobody cleans them up; if not deleted they just pile up as garbage. Does not commit: the caller commits.
    """
    cutoff = _now() - timedelta(seconds=max(0, ttl_s))
    stmt = delete(Conversation).where(
        ~exists().where(ChatMessage.conversation_id == Conversation.id),
        Conversation.created_at < cutoff,
    )
    if owner_id is not None:
        stmt = stmt.where(Conversation.owner_id == owner_id)
    result = await session.execute(stmt)
    return int(result.rowcount or 0)
