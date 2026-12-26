"""Private API for the study service (``asa_common.internal.learning``). The gateway never forwards /internal."""
import uuid
from typing import Optional

from asa_common.internal import require_service
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.kids import adaptive, family, worksheet

router = APIRouter(dependencies=[Depends(require_service("learning"))])


class ChatStart(BaseModel):
    id: uuid.UUID
    grade: int = Field(ge=1, le=12)
    daily_limit_min: Optional[int] = None
    question: str = Field(default="", max_length=8000)     # empty: only the daily limit is checked


@router.post("/chat/start")
async def chat_start(payload: ChatStart):
    """Before a child's question is answered: is today's time used up, and is it a request for a worksheet
    ("Cho em 5 bài tính cộng")? Then ``answer`` is the whole reply and no model is needed."""
    if await family.time_is_up(payload):
        return {"intent": "time_up", "answer": family.TIME_UP_REPLY}
    if adaptive.wants_worksheet(payload.question):
        return {"intent": worksheet.INTENT, "answer": await adaptive.reply(payload.question, payload.grade, payload.id)}
    return {"intent": None, "answer": None}
