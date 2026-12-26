"""Applies status events of the document index to the catalog (Compose service ``study-worker``):

    celery -A app.document_index.status_worker worker -Q document-status-v1
"""
from functools import lru_cache

from asa_common.index_contracts import STATUS_TASK, Event
from asa_common.index_queue import verified_message, worker_app
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import settings
from app.document_index.catalog import invalidate, project_event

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
