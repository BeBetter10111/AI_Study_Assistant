"""Events this service sends (a deleted account or class) and reacts to (a serious alert: e-mail the parent)."""
import uuid
from typing import Dict

from asa_common.events import SAFETY_MAIL, Consumer, Relay, command
from fastapi.concurrency import run_in_threadpool

from app.core import database as coredb
from app.core.email import send_safety_alert_email
from app.models import EventOutbox, FailedEvent, ProcessedEvent, User

relay = Relay(lambda: coredb.async_session(), EventOutbox)
