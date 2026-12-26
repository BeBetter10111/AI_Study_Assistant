"""Date in Vietnam time — streaks roll over at 00:00 Vietnam time, not 00:00 UTC."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Optional

from app.config import settings


def local_tz() -> timezone:
    return timezone(timedelta(hours=settings.practice_utc_offset_hours))


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def local_date(moment: Optional[datetime] = None) -> date:
    moment = moment or utcnow()
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(local_tz()).date()


def seconds_until_local_midnight(moment: Optional[datetime] = None) -> int:
    moment = (moment or utcnow()).astimezone(local_tz())
    tomorrow = datetime.combine(moment.date() + timedelta(days=1), datetime.min.time(), tzinfo=local_tz())
    return max(0, int((tomorrow - moment).total_seconds()))
