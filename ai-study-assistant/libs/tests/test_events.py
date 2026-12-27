"""Outbox -> Redis Stream -> consumer: nothing is lost, nothing is applied twice, forged events are ignored."""
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import Column, String, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base

from asa_common import events
from asa_common.config import settings
from asa_common.testing import redis_for_events

Base = declarative_base()
Outbox, Processed, Failed = events.event_tables(Base)


class Applied(Base):
    __tablename__ = "applied"
    id = Column(String, primary_key=True)


@pytest.fixture
async def env(tmp_path, monkeypatch):
    monkeypatch.setattr(settings._target(), "events_signing_key", "k" * 32)
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/e.db")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    client = redis_for_events()
    yield sessions, client
    await client.flushall()
    await client.aclose()
    await engine.dispose()


async def _applied(sessions):
    async with sessions() as db:
        return await db.scalar(select(func.count()).select_from(Applied))


async def _send(sessions, relay, **payload):
    async with sessions() as db:
        relay.emit(db, events.USER_DELETED, **payload)
        await db.commit()
    await relay.publish_once()


def _consumer(sessions, client, handler, group="learning"):
    return events.Consumer(group, sessions, Processed, Failed, {events.USER_DELETED: handler}, client=client)


async def test_event_reaches_the_consumer_once(env):
    sessions, client = env
    relay = events.Relay(sessions, Outbox, client)
    cleaned = []

    async def handler(db, payload):
        db.add(Applied(id=payload["user_id"]))

        async def after():
            cleaned.append(payload["user_id"])
        return after

    uid = uuid.uuid4()
    await _send(sessions, relay, user_id=uid)
    assert await relay.publish_once() == 0                     # published rows are not sent again

    consumer = _consumer(sessions, client, handler)
    await consumer.ensure_group()
    await consumer.read_once(block_ms=None)
    assert await _applied(sessions) == 1 and cleaned == [str(uid)]

    [(_, fields)] = await client.xrange(settings.events_stream)
    await client.xadd(settings.events_stream, fields)          # the same event delivered again
    await consumer.read_once(block_ms=None)
    assert await _applied(sessions) == 1 and cleaned == [str(uid)]


async def test_rolled_back_change_announces_nothing(env):
    sessions, client = env
    relay = events.Relay(sessions, Outbox, client)
    async with sessions() as db:
        relay.emit(db, events.USER_DELETED, user_id="x")
        await db.rollback()
    assert await relay.publish_once() == 0


async def test_failed_handler_is_retried_and_its_changes_are_rolled_back(env):
    sessions, client = env
    relay = events.Relay(sessions, Outbox, client)
    attempts = []

    async def handler(db, payload):
        db.add(Applied(id="a"))
        await db.flush()
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("database hiccup")

    await _send(sessions, relay, user_id="a")
    consumer = _consumer(sessions, client, handler)
    await consumer.ensure_group()
    await consumer.read_once(block_ms=None)
    assert await _applied(sessions) == 0
    # Another instance of the service picks up what the first one left pending.
    await _consumer(sessions, client, handler).read_once(block_ms=None, retry_idle_ms=0)
    assert len(attempts) == 2 and await _applied(sessions) == 1


async def test_event_sent_before_the_consumer_exists_is_still_delivered(env):
    sessions, client = env
    await _send(sessions, events.Relay(sessions, Outbox, client), user_id="late")

    async def handler(db, payload):
        db.add(Applied(id=payload["user_id"]))

    consumer = _consumer(sessions, client, handler)
    await consumer.ensure_group()
    await consumer.ensure_group()                              # idempotent
    await consumer.read_once(block_ms=None)
    assert await _applied(sessions) == 1


async def test_forged_event_is_dropped(env):
    sessions, client = env
    fields = events.encode(uuid.uuid4(), events.USER_DELETED, {"user_id": "victim"})
    await client.xadd(settings.events_stream, {**fields, "payload": '{"user_id":"other"}'})

    async def handler(db, payload):
        raise AssertionError("must not run")

    consumer = _consumer(sessions, client, handler)
    await consumer.ensure_group()
    await consumer.read_once(block_ms=None)
    assert (await client.xpending(settings.events_stream, "learning"))["pending"] == 0


# --- Repeated failures ---------------------------------------------------------------------------------------------
async def _rows(sessions, table):
    async with sessions() as db:
        return (await db.scalars(select(table))).all()


def _applying(broken=()):
    async def handler(db, payload):
        if payload["user_id"] in broken:
            raise KeyError("a private detail")
        db.add(Applied(id=payload["user_id"]))
    return handler


def test_the_wait_doubles_up_to_an_hour_and_covers_a_day():
    waits = [events.retry_wait_ms(n) // 1000 for n in range(1, events.MAX_ATTEMPTS)]
    assert waits[:4] == [30, 60, 120, 240] and max(waits) == waits[-1] == 3600
    assert 20 * 3600 < sum(waits) < 26 * 3600


async def test_a_failed_event_rests_before_the_next_attempt(env):
    sessions, client = env
    await _send(sessions, events.Relay(sessions, Outbox, client), user_id="a")
    attempts = []

    async def handler(db, payload):
        attempts.append(1)
        raise RuntimeError

    consumer = _consumer(sessions, client, handler)
    await consumer.ensure_group()
    await consumer.read_once(block_ms=None)
    await consumer.read_once(block_ms=None)
    assert len(attempts) == 1
    await consumer.read_once(block_ms=None, retry_idle_ms=0)
    assert len(attempts) == 2


async def test_an_event_that_keeps_failing_is_set_aside_and_holds_nothing_up(env, monkeypatch):
    sessions, client = env
    monkeypatch.setattr(events, "MAX_ATTEMPTS", 3)
    relay, broken = events.Relay(sessions, Outbox, client), {"bad"}
    await _send(sessions, relay, user_id="bad")
    consumer = _consumer(sessions, client, _applying(broken))
    await consumer.ensure_group()
    await consumer.read_once(block_ms=None, retry_idle_ms=0)
    await _send(sessions, relay, user_id="good")
    await consumer.read_once(block_ms=None, retry_idle_ms=0)
    assert await _applied(sessions) == 1 and await _rows(sessions, Failed) == []
    await consumer.read_once(block_ms=None, retry_idle_ms=0)
    [row] = await _rows(sessions, Failed)
    assert (row.type, row.payload, row.error, row.attempts) == (events.USER_DELETED, {"user_id": "bad"}, "KeyError", 3)
    assert (await client.xpending(settings.events_stream, "learning"))["pending"] == 0
    assert str(row.id) in (text := await events.report(relay, consumer)) and "failed: 1" in text

    with pytest.raises(KeyError):                              # still broken: it stays on the list
        await consumer.retry(row.id)
    assert len(await _rows(sessions, Failed)) == 1
    broken.clear()
    assert await consumer.retry(row.id)
    assert await _applied(sessions) == 2 and await _rows(sessions, Failed) == []
    assert not await consumer.retry(row.id)


async def test_an_event_that_kills_the_process_is_set_aside_without_another_attempt(env, monkeypatch):
    sessions, client = env
    monkeypatch.setattr(events, "MAX_ATTEMPTS", 1)
    await _send(sessions, events.Relay(sessions, Outbox, client), user_id="a")
    consumer = _consumer(sessions, client, _applying())
    await consumer.ensure_group()
    await client.xreadgroup("learning", "dead", {settings.events_stream: ">"})      # delivered, never finished
    await consumer.read_once(block_ms=None, retry_idle_ms=0)
    assert [r.error for r in await _rows(sessions, Failed)] == ["Interrupted"] and await _applied(sessions) == 0


async def test_an_action_is_repeated_until_it_works_and_then_never_again(env):
    sessions, client = env
    relay, calls = events.Relay(sessions, Outbox, client), []

    async def action(payload):
        calls.append(payload["child_id"])
        if len(calls) == 1:
            raise OSError("mail server is down")

    async with sessions() as db:
        relay.emit(db, events.SAFETY_MAIL, child_id="c")
        await db.commit()
    await relay.publish_once()
    consumer = events.Consumer("identity", sessions, Processed, Failed, actions={events.SAFETY_MAIL: action}, client=client)
    await consumer.ensure_group()
    for _ in range(3):
        await consumer.read_once(block_ms=None, retry_idle_ms=0)
    assert calls == ["c", "c"]
    assert await relay.replay(hours=1) == 1 and await relay.publish_once() == 1
    await consumer.read_once(block_ms=None)
    assert calls == ["c", "c"]


# --- Repair and clean-up -------------------------------------------------------------------------------------------
async def test_events_redis_lost_can_be_sent_again(env):
    sessions, client = env
    relay = events.Relay(sessions, Outbox, client)
    consumer = _consumer(sessions, client, _applying())
    await consumer.ensure_group()
    await _send(sessions, relay, user_id="seen")
    await consumer.read_once(block_ms=None)
    await _send(sessions, relay, user_id="lost")
    await client.flushall()
    await consumer.ensure_group()
    assert await relay.replay(hours=2) == 2 and await relay.publish_once() == 2
    await consumer.read_once(block_ms=None)
    assert {r.id for r in await _rows(sessions, Applied)} == {"seen", "lost"}


async def test_only_old_and_finished_rows_are_deleted(env):
    sessions, client = env
    now, day = events._now(), timedelta(days=1)
    old, recent = uuid.uuid4(), uuid.uuid4()
    async with sessions() as db:
        db.add_all([
            Outbox(type="old", payload={}, created_at=now - 15 * day, published_at=now),
            Outbox(type="recent", payload={}, created_at=now - 13 * day, published_at=now - 13 * day),
            Outbox(type="unsent", payload={}, created_at=now - 99 * day),
            Processed(id=old, processed_at=now - 31 * day), Processed(id=recent, processed_at=now - 29 * day),
            Failed(id=old, type="t", payload={}, error="E", attempts=30, failed_at=now - 99 * day)])
        await db.commit()
    await events.Relay(sessions, Outbox, client).purge_hourly()
    await _consumer(sessions, client, _applying()).purge_hourly()
    assert {r.type for r in await _rows(sessions, Outbox)} == {"recent", "unsent"}
    assert [r.id for r in await _rows(sessions, Processed)] == [recent] and len(await _rows(sessions, Failed)) == 1
    assert events.KEEP_PROCESSED > events.KEEP_OUTBOX          # a replay must meet the ids of what was handled


def test_the_command_line(env, capsys):
    sessions, client = env
    relay = events.Relay(sessions, Outbox, client)
    events.command(relay, argv=["replay", "--hours", "2"])
    assert "0 event(s)" in capsys.readouterr().out
    with pytest.raises(SystemExit):                            # a service that sends nothing cannot replay
        events.command(consumer=_consumer(sessions, client, _applying()), argv=["replay", "--hours", "2"])
