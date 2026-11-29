"""Task Celery của phòng luyện code — chạy trên queue riêng ``practice`` (service ``practice-worker``).

Chỉ có việc CHẤM BÀI ở đây: nó cần mạng tới judge nhưng không cần LLM. (Pipeline soạn đề chạy trong tiến trình API
vì backend vLLM nhúng model ngay trong tiến trình đó — xem ``app.practice.authoring.jobs``.)
"""
import logging
import uuid

from sqlalchemy.orm import Session

from app.practice import events, judging
from app.practice.judge_client import JudgeUnavailable, get_judge_client
from app.worker.celery_app import celery_app
from app.worker.tasks import _get_sync_engine

logger = logging.getLogger(__name__)


@celery_app.task(name="task_judge_submission", bind=True, max_retries=3, acks_late=True)
def task_judge_submission(self, submission_id: str):
    final_attempt = self.request.retries >= self.max_retries
    with Session(_get_sync_engine()) as session:
        try:
            return judging.judge_submission(session, uuid.UUID(submission_id), get_judge_client(), events.publish,
                                            final_attempt=final_attempt)
        except JudgeUnavailable as exc:
            raise self.retry(exc=exc, countdown=2 ** (self.request.retries + 1))
