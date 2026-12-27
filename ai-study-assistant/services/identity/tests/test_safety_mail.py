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


async def test_the_mail_goes_to_the_parent_only(app_client, sent):
    linked, alone = await _pupils(app_client)
    for child_id in (linked["id"], alone["id"], uuid.uuid4()):
        await events.safety_mail(_payload(child_id))
    [message] = sent
    assert message["To"] == "mom@example.com" and "Bé 1" in message["Subject"]
    assert "Buồn bã" in message.get_content() and "10:00" in message.get_content()


async def test_a_mail_server_that_is_down_only_delays_the_mail(app_client, sent, monkeypatch):
    linked, _ = await _pupils(app_client)
    monkeypatch.setattr(common._target(), "events_signing_key", "k" * 32)
    client = redis_for_events()
    monkeypatch.setattr(events.consumer, "client", client)
    await client.xadd(common.events_stream, bus.encode(uuid.uuid4(), bus.SAFETY_MAIL, _payload(linked["id"])))

    def refuse(message):
        raise smtplib.SMTPServerDisconnected("down")

    async def handled():
        async with coredb.async_session() as db:
            return await db.scalar(select(func.count()).select_from(ProcessedEvent))

    with monkeypatch.context() as down:
        down.setattr(email, "_send", refuse)
        await events.consumer.ensure_group()
        await events.consumer.read_once(block_ms=None)
    assert sent == [] and await handled() == 0
    for _ in range(2):
        await events.consumer.read_once(block_ms=None, retry_idle_ms=0)
    assert len(sent) == 1 and await handled() == 1
    await client.flushall()
    await client.aclose()


async def test_without_a_mail_server_nothing_is_sent_or_retried(app_client, sent, monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "")
    linked, _ = await _pupils(app_client)
    await events.safety_mail(_payload(linked["id"]))
    assert sent == []
