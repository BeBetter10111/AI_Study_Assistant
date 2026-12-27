"""The e-mail about a serious alert: an event from the learning service, tried again until the mail server takes it."""
import smtplib
import uuid

import pytest
from asa_common import events as bus
from asa_common.config import settings as common
from asa_common.testing import redis_for_events
from sqlalchemy import func, select

import app.core.database as coredb
from app import events
from app.config import settings
from app.core import email
from app.models import ProcessedEvent
from tests.accounts import link, make_class, register


@pytest.fixture
def sent(monkeypatch):
    messages = []
    monkeypatch.setattr(settings, "smtp_host", "mail")
    monkeypatch.setattr(email, "_send", messages.append)
    return messages


async def _pupils(client):
    admin, _ = await register(client, "admin", role="Admin")
    _, mom = await register(client, "mom")
    cls, (linked, alone) = await make_class(client, admin, pupils=2)
    await link(client, mom, cls, linked)
    return linked, alone


def _payload(child_id):
    return {"child_id": str(child_id), "category": "self_harm", "label": "Buồn bã", "when": "10:00"}


