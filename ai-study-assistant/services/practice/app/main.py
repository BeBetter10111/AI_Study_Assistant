"""Practice service: problems, submissions, hints, streaks and badges, problem authoring."""
import logging
from pathlib import Path

from asa_common.schema import ensure_schema
from asa_common.service import create_app

from app.api.endpoints import practice, practice_admin
from app.core import database as coredb
from app.events import consumer
from app.practice.authoring import jobs

logger = logging.getLogger(__name__)


async def startup() -> None:
    await ensure_schema(coredb.engine, Path(__file__).resolve().parents[1] / "migrations")
    # Authoring jobs run on a thread inside this process: one left queued/running by a previous process can never
    # finish, so mark it failed (the board can simply generate again).
    try:
        async with coredb.async_session() as session:
            interrupted = await jobs.recover_interrupted(session)
        if interrupted:
            logger.warning("Marked %d interrupted problem-generation job(s) as failed.", interrupted)
    except Exception:  # noqa: BLE001 - must not stop the service
        logger.warning("Could not recover problem-generation jobs", exc_info=True)


app = create_app("practice", engine=lambda: coredb.engine, startup=startup, background=[consumer.forever])
app.include_router(practice.router, prefix="/api/practice", tags=["practice"])
app.include_router(practice_admin.router, prefix="/api/practice/admin", tags=["practice-admin"])
