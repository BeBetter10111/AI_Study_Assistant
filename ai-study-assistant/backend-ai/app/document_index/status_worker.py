from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import settings
from app.document_index.catalog import invalidate, project_event
from app.document_index.contracts import STATUS_TASK, Event
from app.document_index.queue import verified_message, worker_app

app = worker_app("study_catalog_status")


@lru_cache(maxsize=1)
def engine():
    return create_engine(settings.database_url.replace("+asyncpg", ""), pool_pre_ping=True)


@app.task(name=STATUS_TASK, autoretry_for=(OperationalError,), retry_backoff=True, max_retries=5)
def consume_status(envelope: dict) -> None:
    event = Event.model_validate(verified_message(STATUS_TASK, envelope))
    with Session(engine()) as db:
        command = project_event(db, event)
        db.commit()
    if command is not None:
        invalidate(command)
