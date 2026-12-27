"""Events this service sends (a deleted account or class) and reacts to (a serious alert: e-mail the parent)."""
import uuid
from typing import Dict

from asa_common.events import SAFETY_MAIL, Consumer, Relay, command
from fastapi.concurrency import run_in_threadpool

from app.core import database as coredb
from app.core.email import send_safety_alert_email
from app.models import EventOutbox, FailedEvent, ProcessedEvent, User

relay = Relay(lambda: coredb.async_session(), EventOutbox)


async def safety_mail(payload: Dict) -> None:
    """The child's words are never part of it. A mail server that is down raises, and the event is tried again."""
    async with coredb.async_session() as db:
        child = await db.get(User, uuid.UUID(payload["child_id"]))
        parent = await db.get(User, child.parent_id) if child is not None and child.parent_id else None
    if parent is not None and parent.email:
        await run_in_threadpool(send_safety_alert_email, parent.email, child.full_name or child.username,
                                payload["label"], payload["when"])


consumer = Consumer("identity", lambda: coredb.async_session(), ProcessedEvent, FailedEvent,
                    actions={SAFETY_MAIL: safety_mail})

if __name__ == "__main__":
    command(relay, consumer)
