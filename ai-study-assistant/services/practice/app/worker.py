"""The judging worker (Compose service ``practice-worker``):

    celery -A app.worker worker -Q practice

It needs the judge and this service's database, but no LLM. Problem authoring runs in the API process
(``app.practice.authoring.jobs``), under the same LLM limit as the hints.
"""
import uuid

from celery import Celery
from sqlalchemy.orm import Session

from app.config import settings
from app.core import database as coredb
from app.practice import events, judging
from app.practice.judge_client import JudgeUnavailable, get_judge_client

app = Celery("practice", broker=settings.redis_url, backend=settings.redis_url)
app.conf.task_default_queue = settings.practice_queue
# Fair scheduling for short judge tasks: do not let one worker process hoard several queued submissions.
app.conf.worker_prefetch_multiplier = 1
app.conf.broker_transport_options = {"visibility_timeout": settings.celery_visibility_timeout_s}


@app.task(name="task_judge_submission", bind=True, max_retries=3, acks_late=True, ignore_result=True)
def task_judge_submission(self, submission_id: str):
    final_attempt = self.request.retries >= self.max_retries
    with Session(coredb.sync_engine()) as session:
        try:
            return judging.judge_submission(session, uuid.UUID(submission_id), get_judge_client(), events.publish,
                                            final_attempt=final_attempt)
        except JudgeUnavailable as exc:
            raise self.retry(exc=exc, countdown=2 ** (self.request.retries + 1))
