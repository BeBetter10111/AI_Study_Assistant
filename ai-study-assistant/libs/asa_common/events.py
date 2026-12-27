"""Events between services: a transactional outbox, one Redis Stream, one consumer group per service.

* The sender adds an outbox row in the SAME transaction as the change it announces (``emit``); ``relay_forever``
  publishes it. A crash in between only delays the event.
* Delivery is at least once. The receiver records the event id in the same transaction as the handler's changes, so
  a repeated delivery does nothing. A failing handler leaves the event pending; it is tried again after a growing
  wait and, after ``MAX_ATTEMPTS`` (about a day), put into ``failed_events`` for a person to look at.
* Operating it: ``python -m app.events report | retry EVENT_ID | replay --hours N`` in the service's container.
"""
import argparse
import asyncio
import hashlib
import hmac
import json
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple

from sqlalchemy import JSON, Column, DateTime, Integer, String, Uuid, delete, func, select, update

from asa_common.config import settings

logger = logging.getLogger(__name__)
RETRY_IDLE_MS = 30_000                  # the first wait; it doubles with every attempt
RETRY_MAX_MS = 3_600_000
MAX_ATTEMPTS = 30
RETRIES_PER_ROUND = 20                  # so that many failing events do not hold up new ones
STREAM_MAX_LENGTH = 100_000
# A replayed event must still be known to its receivers: processed ids outlive the events that can be replayed.
KEEP_OUTBOX = timedelta(days=14)
KEEP_PROCESSED = timedelta(days=30)
PURGE_EVERY_S = 3600

USER_DELETED = "user.deleted"          # {"user_id"}
CLASS_DELETED = "class.deleted"        # {"class_id"}
CHILD_TURN = "child.turn"              # {"user_id", "intent"}
CHILD_SAFETY = "child.safety"          # {"user_id", "category", "linked": has a parent}: never the words
SAFETY_MAIL = "safety.mail"            # {"child_id", "category", "label", "when"}: never the words

AfterCommit = Optional[Callable[[], Awaitable[None]]]
Handler = Callable[[Any, Dict], Awaitable[AfterCommit]]
Action = Callable[[Dict], Awaitable[None]]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def event_tables(base) -> Tuple[type, type, type]:
    """The bookkeeping tables, in the calling service's own metadata: (EventOutbox, ProcessedEvent, FailedEvent)."""

    class EventOutbox(base):
        __tablename__ = "event_outbox"
        id = Column(Uuid, primary_key=True, default=uuid.uuid4)
        type = Column(String(64), nullable=False)
        payload = Column(JSON, nullable=False)
        created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
        published_at = Column(DateTime(timezone=True), nullable=True)

    class ProcessedEvent(base):
        __tablename__ = "processed_events"
        id = Column(Uuid, primary_key=True)
        processed_at = Column(DateTime(timezone=True), nullable=False, default=_now)

    class FailedEvent(base):
        __tablename__ = "failed_events"
        id = Column(Uuid, primary_key=True)
        type = Column(String(64), nullable=False)
        payload = Column(JSON, nullable=False)
        error = Column(String(100), nullable=False)      # the kind of error only: messages may hold personal data
        attempts = Column(Integer, nullable=False)
        failed_at = Column(DateTime(timezone=True), nullable=False, default=_now)

    return EventOutbox, ProcessedEvent, FailedEvent


def _signature(event_id: str, kind: str, payload: str) -> str:
    if not settings.events_signing_key:
        raise RuntimeError("Set EVENTS_SIGNING_KEY for events between services")
    message = "\n".join((event_id, kind, payload)).encode()
    return hmac.new(settings.events_signing_key.encode(), message, hashlib.sha256).hexdigest()


def encode(event_id, kind: str, payload: Dict) -> Dict[str, str]:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return {"id": str(event_id), "type": kind, "payload": body, "signature": _signature(str(event_id), kind, body)}


def decode(fields: Dict[str, str]) -> Tuple[uuid.UUID, str, Dict]:
    expected = _signature(fields["id"], fields["type"], fields["payload"])
    if not hmac.compare_digest(expected, fields.get("signature", "")):
        raise ValueError("Invalid event signature")
    return uuid.UUID(fields["id"]), fields["type"], json.loads(fields["payload"])


def redis_client():
    import redis.asyncio as aioredis

    return aioredis.from_url(settings.redis_url, decode_responses=True, socket_connect_timeout=3)


class _Housekeeping:
    """Deletes old bookkeeping rows, at most once an hour."""
    sessions: Callable
    _next_purge = 0.0

    def _expired(self):
        raise NotImplementedError

    async def purge(self) -> int:
        async with self.sessions() as db:
            deleted = (await db.execute(self._expired())).rowcount
            await db.commit()
            return deleted

    async def purge_hourly(self) -> None:
        if time.monotonic() < self._next_purge:
            return
        self._next_purge = time.monotonic() + PURGE_EVERY_S
        try:
            await self.purge()
        except Exception as exc:  # noqa: BLE001 - next hour is early enough
            logger.warning("Old event rows were not deleted (%s)", type(exc).__name__)


class Relay(_Housekeeping):
    """Publishes the outbox. ``wake()`` after a commit sends at once instead of at the next poll."""

    def __init__(self, sessions: Callable, outbox: type, client=None):
        self.sessions, self.outbox, self.client = sessions, outbox, client
        self._wake = asyncio.Event()

    def emit(self, db, kind: str, **payload) -> None:
        """Queue an event in the caller's transaction (the caller commits)."""
        db.add(self.outbox(type=kind, payload={k: str(v) if isinstance(v, uuid.UUID) else v
                                              for k, v in payload.items()}))

    def wake(self) -> None:
        self._wake.set()

    def _expired(self):
        # By age, not by when it was published: a replay must not extend an event's life beyond KEEP_PROCESSED.
        return delete(self.outbox).where(self.outbox.published_at.is_not(None),
                                         self.outbox.created_at < _now() - KEEP_OUTBOX)

    async def replay(self, hours: float) -> int:
        """Publish again what was published in the last hours, after Redis lost data. Receivers skip what they know."""
        async with self.sessions() as db:
            count = (await db.execute(update(self.outbox).where(
                self.outbox.published_at >= _now() - timedelta(hours=hours)).values(published_at=None))).rowcount
            await db.commit()
            return count

    async def publish_once(self) -> int:
        self.client = self.client or redis_client()
        async with self.sessions() as db:
            rows = (await db.scalars(
                select(self.outbox).where(self.outbox.published_at.is_(None))
                .order_by(self.outbox.created_at).limit(100).with_for_update(skip_locked=True)
            )).all()
            for row in rows:
                await self.client.xadd(settings.events_stream, encode(row.id, row.type, row.payload),
                                       maxlen=STREAM_MAX_LENGTH, approximate=True)
                row.published_at = _now()
            await db.commit()
            return len(rows)

    async def forever(self) -> None:
        while True:
            self._wake.clear()
            await self.purge_hourly()
            try:
                if await self.publish_once():
                    continue
            except Exception as exc:  # noqa: BLE001 - Redis or the database may be restarting
                logger.warning("Event publishing is delayed (%s)", type(exc).__name__)
            try:
                await asyncio.wait_for(self._wake.wait(), settings.events_poll_interval_s)
            except asyncio.TimeoutError:
                pass


def retry_wait_ms(attempts: int, first_ms: int = RETRY_IDLE_MS) -> int:
    """How long an event rests after its n-th failed attempt."""
    return min(first_ms * 2 ** (attempts - 1), RETRY_MAX_MS)


class Consumer(_Housekeeping):
    """``handlers`` change the given session, which is committed together with the event's id. ``actions`` have an
    effect outside the database (an e-mail) and run without a transaction: after a crash at the wrong moment such an
    effect may happen twice, but it is never lost."""

    def __init__(self, group: str, sessions: Callable, processed: type, failed: type,
                 handlers: Optional[Dict[str, Handler]] = None, actions: Optional[Dict[str, Action]] = None, client=None):
        self.group, self.sessions, self.processed, self.failed = group, sessions, processed, failed
        self.handlers, self.actions, self.client = handlers or {}, actions or {}, client
        self.name = uuid.uuid4().hex

    def _expired(self):
        return delete(self.processed).where(self.processed.processed_at < _now() - KEEP_PROCESSED)

    async def _known(self, db, event_id: uuid.UUID) -> bool:
        return await db.get(self.processed, event_id) is not None

    async def _record(self, db, event_id: uuid.UUID) -> None:
        db.add(self.processed(id=event_id))
        await db.execute(delete(self.failed).where(self.failed.id == event_id))
        await db.flush()

    async def apply(self, event_id: uuid.UUID, kind: str, payload: Dict) -> None:
        """Handle an event unless that was done before. Raises when it could not be handled."""
        action, handler, after = self.actions.get(kind), self.handlers.get(kind), None
        if action is not None:
            async with self.sessions() as db:
                if await self._known(db, event_id):
                    return
            await action(payload)
            async with self.sessions() as db:
                await self._record(db, event_id)
                await db.commit()
        elif handler is not None:
            async with self.sessions() as db:
                if await self._known(db, event_id):
                    return
                await self._record(db, event_id)
                after = await handler(db, payload)
                await db.commit()
        if after is not None:
            try:
                await after()
            except Exception:  # noqa: BLE001 - e.g. files: their own sweep removes what is left
                logger.exception("Cleanup after event %s (%s) failed", event_id, kind)

    async def retry(self, event_id: uuid.UUID) -> bool:
        """Handle an event from ``failed_events`` again; False: there is none with this id."""
        async with self.sessions() as db:
            row = await db.get(self.failed, event_id)
        if row is None:
            return False
        await self.apply(row.id, row.type, row.payload)
        return True

    async def _give_up(self, event_id: uuid.UUID, kind: str, payload: Dict, error: str, attempts: int) -> None:
        async with self.sessions() as db:
            if not await self._known(db, event_id):
                await db.merge(self.failed(id=event_id, type=kind, payload=payload, error=error[:100],
                                           attempts=attempts, failed_at=_now()))
                await db.commit()
        logger.error("Gave up on event %s (%s) in %s after %d attempts (%s); see failed_events",
                     event_id, kind, self.group, attempts, error)

    async def ensure_group(self) -> None:
        import redis

        self.client = self.client or redis_client()
        try:
            await self.client.xgroup_create(settings.events_stream, self.group, id="0", mkstream=True)
        except redis.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def _process(self, message_id: str, fields: Dict[str, str], attempt: int = 1) -> None:
        try:
            event = decode(fields)
        except (KeyError, ValueError) as exc:
            logger.error("Dropped a malformed event %s (%s)", message_id, type(exc).__name__)
        else:
            try:
                if attempt > MAX_ATTEMPTS:      # the last attempt ended with the process, not with an error
                    await self._give_up(*event, "Interrupted", attempt - 1)
                else:
                    try:
                        await self.apply(*event)
                    except Exception as exc:  # noqa: BLE001
                        if attempt < MAX_ATTEMPTS:
                            raise
                        await self._give_up(*event, type(exc).__name__, attempt)
            except Exception:  # noqa: BLE001 - stays pending
                logger.exception("Event %s (%s) failed in %s (attempt %d); it will be retried",
                                 event[0], event[1], self.group, attempt)
                return
        await self.client.xack(settings.events_stream, self.group, message_id)

    async def _retry_pending(self, first_ms: int) -> None:
        """Take over events that failed, here or in an instance that is gone, once they have rested long enough."""
        stream, start, done = settings.events_stream, "-", 0
        while done < RETRIES_PER_ROUND:
            page = await self.client.xpending_range(stream, self.group, start, "+", 100)
            for entry in page:
                message_id, attempts = entry["message_id"], max(entry["times_delivered"], 1)
                wait = retry_wait_ms(attempts, first_ms)
                if entry["time_since_delivered"] < wait or done >= RETRIES_PER_ROUND:
                    continue
                # Only one instance gets it: claiming resets the idle time.
                for _, fields in await self.client.xclaim(stream, self.group, self.name, wait, [message_id]):
                    done += 1
                    if fields:
                        await self._process(message_id, fields, attempts + 1)
            if len(page) < 100:
                return
            start = "(" + page[-1]["message_id"]

    async def read_once(self, block_ms: Optional[int] = 5000, retry_idle_ms: int = RETRY_IDLE_MS) -> None:
        await self._retry_pending(retry_idle_ms)
        for _stream, messages in await self.client.xreadgroup(
                self.group, self.name, {settings.events_stream: ">"}, count=50, block=block_ms) or []:
            for message_id, fields in messages:
                await self._process(message_id, fields)

    async def forever(self) -> None:
        ready = False
        while True:
            await self.purge_hourly()
            try:
                if not ready:
                    await self.ensure_group()
                    ready = True
                await self.read_once()
            except Exception as exc:  # noqa: BLE001 - Redis may be restarting
                ready = False
                logger.warning("Event consumer %s is waiting for Redis (%s)", self.group, type(exc).__name__)
                await asyncio.sleep(3)


async def report(relay: Optional[Relay], consumer: Optional[Consumer]) -> str:
    lines = []
    if relay is not None:
        async with relay.sessions() as db:
            waiting, oldest = (await db.execute(select(func.count(), func.min(relay.outbox.created_at))
                                                .where(relay.outbox.published_at.is_(None)))).one()
        lines.append(f"not sent yet: {waiting}" + (f" (oldest {oldest:%Y-%m-%d %H:%M})" if waiting else ""))
    if consumer is not None:
        import redis

        consumer.client = consumer.client or redis_client()
        try:
            groups = await consumer.client.xinfo_groups(settings.events_stream)
            pending = next((g["pending"] for g in groups if g["name"] == consumer.group), 0)
        except redis.ResponseError:      # no event was ever sent
            pending = 0
        except redis.RedisError as exc:
            pending = f"unknown, Redis does not answer ({type(exc).__name__})"
        lines.append(f"received, waiting for another attempt: {pending}")
        async with consumer.sessions() as db:
            failed = (await db.scalars(select(consumer.failed).order_by(consumer.failed.failed_at))).all()
        lines.append(f"failed: {len(failed)}")
        lines += [f"  {row.id}  {row.type}  {row.error}  {row.attempts} attempts  {row.failed_at:%Y-%m-%d %H:%M}"
                  for row in failed]
    return "\n".join(lines)


def command(relay: Optional[Relay] = None, consumer: Optional[Consumer] = None, argv=None) -> None:
    """``python -m app.events``: look at the events of one service and repair them."""
    parser = argparse.ArgumentParser(prog="python -m app.events")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("report", help="events not sent yet, waiting for another attempt, and failed")
    if consumer is not None:
        commands.add_parser("retry", help="handle a failed event again").add_argument("event_id", type=uuid.UUID)
    if relay is not None:
        commands.add_parser("replay", help="send again what was sent in the last hours, after Redis lost data"
                            ).add_argument("--hours", type=float, required=True)
    args = parser.parse_args(argv)
    if args.command == "report":
        print(asyncio.run(report(relay, consumer)))
    elif args.command == "replay":
        print(f"{asyncio.run(relay.replay(args.hours))} event(s) will be sent again")
    elif asyncio.run(consumer.retry(args.event_id)):
        print("done")
    else:
        parser.exit(1, "There is no failed event with this id\n")
