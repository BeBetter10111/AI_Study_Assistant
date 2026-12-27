"""Learning service: the kids screen, the family report, class practice tests."""
import logging
from pathlib import Path

from asa_common.schema import ensure_schema
from asa_common.service import create_app

from app.api import internal
from app.api.endpoints import family, kids_practice, kids_vietnamese, kids_writing, school, school_admin, teacher
from app.core import database as coredb
from app.events import consumer
from app.outbox import relay
from app.school import jobs, photo

logger = logging.getLogger(__name__)


async def startup() -> None:
    await ensure_schema(coredb.engine, Path(__file__).resolve().parents[1] / "migrations")
    # The AI steps of class tests run inside this process: put back what a restart cut short, so it can be retried.
    for recover, what in ((jobs.recover_interrupted, "practice-test AI job(s)"),
                          (photo.recover_interrupted, "exam paper(s) being read")):
        try:
            async with coredb.async_session() as session:
                interrupted = await recover(session)
            if interrupted:
                logger.warning("Recovered %d interrupted %s.", interrupted, what)
        except Exception:  # noqa: BLE001 - must not stop the service
            logger.warning("Could not recover %s", what, exc_info=True)


app = create_app(
    "learning", engine=lambda: coredb.engine, startup=startup,
    background=[relay.forever, consumer.forever, photo.purge_forever],
    # Photos of a practice test done on paper (pupil: …/photos, teacher: …/papers).
    upload_limits=[(r"/api/(?:school/exams/[^/]+/photos|teacher/exams/[^/]+/papers)", photo.MAX_BODY_BYTES)],
)
app.include_router(family.router, prefix="/api/family", tags=["family"])
app.include_router(kids_practice.router, prefix="/api/kids", tags=["kids"])
app.include_router(kids_vietnamese.router, prefix="/api/kids", tags=["kids"])
app.include_router(kids_writing.router, prefix="/api/kids", tags=["kids"])
app.include_router(school_admin.router, prefix="/api/admin/school", tags=["school-admin"])
app.include_router(teacher.router, prefix="/api/teacher", tags=["teacher"])
app.include_router(school.router, prefix="/api/school", tags=["school"])
app.include_router(internal.router, prefix="/internal/v1", include_in_schema=False)
