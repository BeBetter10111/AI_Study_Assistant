"""What the chat exchanges with the learning service about a child: the daily limit and worksheets before a question is
answered, and (as events) what was asked for the family report. Chat keeps working when that service is down."""
import logging
from typing import Dict, Optional

from asa_common.education import grade_of
from asa_common.events import CHILD_SAFETY, CHILD_TURN
from asa_common.internal import Rejected, ServiceUnavailable, learning
from asa_common.principal import Principal

from app.core import database as coredb
from app.events import relay

logger = logging.getLogger(__name__)
START_TIMEOUT_S = 5.0


async def start(user: Principal, question: str) -> Dict[str, Optional[str]]:
    """{"intent", "answer"}: "time_up", or a worksheet for "Cho em 5 bài tính cộng"; intent None = answer it here."""
    try:
        return await learning.post("/internal/v1/chat/start", {
            "id": str(user.id), "grade": grade_of(user), "daily_limit_min": user.daily_limit_min,
            "question": question}, timeout=START_TIMEOUT_S)
    except (ServiceUnavailable, Rejected):
        logger.warning("Learning service unavailable: daily limit and worksheets skipped")
        return {"intent": None, "answer": None}


async def _send(kind: str, **payload) -> None:
    try:
        async with coredb.async_session() as db:
            relay.emit(db, kind, **payload)
            await db.commit()
        relay.wake()
    except Exception:  # noqa: BLE001 - must not break the chat
        logger.exception("Could not queue event %s", kind)


async def record_turn(user: Principal, intent: str) -> None:
    await _send(CHILD_TURN, user_id=user.id, intent=intent)


async def record_safety(user: Principal, category: str) -> None:
    """The category only; the child's words never leave this service."""
    await _send(CHILD_SAFETY, user_id=user.id, category=category, linked=user.parent_id is not None)
