from celery import Celery

from app.config import settings

celery_app = Celery(
    "ai_study_assistant",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.worker.tasks", "app.worker.practice_tasks"],
)
# Judging runs on its own queue (service `practice-worker`) so a long document ingestion on the default queue
# never delays a verdict. The default worker (no -Q) keeps consuming only the "celery" queue.
celery_app.conf.task_routes = {"task_judge_submission": {"queue": settings.practice_queue}}
# Fair scheduling for short judge tasks: do not let one worker process hoard several queued submissions.
celery_app.conf.worker_prefetch_multiplier = 1
