"""Private API for the other services (``asa_common.internal.study``). The gateway never forwards /internal."""
import uuid
from types import SimpleNamespace
from typing import Dict

from asa_common.internal import require_service
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.document_index import client as index_client
from app.models import ChatMessage, Conversation, Document

router = APIRouter(dependencies=[Depends(require_service("study"))])
RECENT_QUESTIONS = 30


@router.get("/recent-questions")
async def recent_questions(user_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """The last questions of a child, for the parent's report (the learning service checks who is asking)."""
    rows = (await db.execute(
        select(ChatMessage.content, ChatMessage.created_at)
        .join(Conversation, Conversation.id == ChatMessage.conversation_id)
        .where(Conversation.owner_id == user_id, ChatMessage.role == "user")
        .order_by(ChatMessage.created_at.desc()).limit(RECENT_QUESTIONS)
    )).all()
    return {"questions": [{"text": text, "at": at} for text, at in rows]}


class MaterialSearch(BaseModel):
    user_id: uuid.UUID
    query: str = Field(min_length=1, max_length=4000)
    limit: int = Field(default=4, ge=1, le=20)


@router.post("/materials/search")
async def search_materials(payload: MaterialSearch, db: AsyncSession = Depends(get_db)):
    """Passages of the user's OWN documents, each with the name of its document."""
    hits = await index_client.search(SimpleNamespace(id=payload.user_id), payload.query, payload.limit, policy="owner")
    ids = {uuid.UUID(hit["document_id"]) for hit in hits}
    names = dict((await db.execute(select(Document.id, Document.filename).where(Document.id.in_(ids)))).all())
    return {"hits": [{**hit, "filename": names[uuid.UUID(hit["document_id"])]} for hit in hits
                     if uuid.UUID(hit["document_id"]) in names]}


class Sources(BaseModel):
    user_id: uuid.UUID
    sources: Dict[str, int]


@router.post("/materials/current")
async def current_sources(payload: Sources):
    """Which of these documents (id -> revision) the user still owns, with their current revision."""
    return {"sources": await index_client.published(
        SimpleNamespace(id=payload.user_id), policy="owner", candidates=payload.sources)}
