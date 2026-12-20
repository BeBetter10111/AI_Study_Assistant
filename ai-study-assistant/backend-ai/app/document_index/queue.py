import hashlib
import hmac
import json

from celery import Celery

from app.config import settings
from app.document_index.contracts import (
    COMMAND_QUEUE,
    COMMAND_TASK,
    PROBE_TASK,
    RECONCILE_TASK,
    STATUS_QUEUE,
    STATUS_TASK,
)

transport_options = {
    "visibility_timeout": settings.celery_visibility_timeout_s,
    "socket_connect_timeout": 3,
    "socket_timeout": 3,
}

publisher = Celery("document_index_publisher", broker=settings.redis_url, set_as_current=False)
publisher.conf.broker_transport_options = transport_options


def _signature(task: str, message: dict) -> str:
    if not settings.index_service_token:
        raise RuntimeError("Set INDEX_SERVICE_TOKEN for document index messaging")
    body = json.dumps(message, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(settings.index_service_token.encode(), task.encode() + b"\n" + body, hashlib.sha256).hexdigest()


def verified_message(task: str, envelope: dict) -> dict:
    message, digest = envelope.get("message"), envelope.get("signature")
    if not isinstance(message, dict) or not isinstance(digest, str) or not hmac.compare_digest(
        _signature(task, message).encode(), digest.encode(),
    ):
        raise ValueError("Invalid document index message signature")
    return message


def publish(task: str, message: dict, priority: int = 0) -> None:
    queue = STATUS_QUEUE if task == STATUS_TASK else COMMAND_QUEUE
    envelope = {"message": message, "signature": _signature(task, message)}
    publisher.send_task(task, args=[envelope], queue=queue, priority=priority, retry=False, ignore_result=True)


def worker_app(name: str) -> Celery:
    app = Celery(name, broker=settings.redis_url)
    app.conf.update(
        broker_transport_options=transport_options,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        task_ignore_result=True,
        worker_prefetch_multiplier=1,
        task_routes={
            COMMAND_TASK: {"queue": COMMAND_QUEUE},
            PROBE_TASK: {"queue": COMMAND_QUEUE},
            RECONCILE_TASK: {"queue": COMMAND_QUEUE},
            STATUS_TASK: {"queue": STATUS_QUEUE},
        },
    )
    return app
