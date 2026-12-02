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
# Redis re-delivers any message not acked within ``visibility_timeout`` (default 1 h). A task prefetched behind a
# 20-30 min book ingestion can wait longer than that, so it was re-queued and the same book was indexed again and
# again. Keep it well above the longest expected wait.
celery_app.conf.broker_transport_options = {"visibility_timeout": settings.celery_visibility_timeout_s}

# Redis message priorities: 0 is consumed first. Shared library textbooks jump ahead of personal uploads.
PRIORITY_LIBRARY = 0
PRIORITY_PERSONAL = 6
