"""Luật streak / xu / huy hiệu: thuần (pure) + ghi DB (idempotent, trần ngày, giờ Việt Nam)."""
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.models import Base, CoinTransaction, HintRequest, Problem, Submission, User, UserBadge
from app.practice import clock
from app.practice.gamification import (
    award_for_accepted,
    displayed_streak,
    earned_badges,
    next_streak,
    solve_coins,
)
from tests.practice_fixtures import _sqlite_savepoint_fix

D = date(2026, 11, 20)


def test_solve_coins_and_hint_penalty():
    assert [solve_coins("medium", h) for h in range(4)] == [20, 15, 10, 5]
    assert solve_coins("hard", 0) == 40 and solve_coins("easy", 9) == 2


def test_next_streak_rules():
    assert next_streak(0, 0, None, D) == (1, 1, True)
    assert next_streak(4, 6, D - timedelta(days=1), D) == (5, 6, True)
    assert next_streak(4, 6, D, D) == (4, 6, False)              # second solve the same day
    assert next_streak(9, 9, D - timedelta(days=2), D) == (1, 9, True)  # a missed day resets
    assert displayed_streak(5, D - timedelta(days=1), D) == 5      # still alive until tonight
    assert displayed_streak(5, D - timedelta(days=2), D) == 0


def test_local_date_uses_vietnam_midnight():
    late_utc = datetime(2026, 11, 20, 17, 30, tzinfo=timezone.utc)  # 00:30 on Nov 21 in Vietnam
    assert clock.local_date(late_utc) == date(2026, 11, 21)
    assert clock.local_date(datetime(2026, 11, 20, 16, 59)) == date(2026, 11, 20)  # naive = UTC


def test_earned_badges():
    codes = earned_badges(solved=10, hard_solved=1, no_hint_solved=5, first_try_solved=2, failed_attempts_before=6,
                          streak=7)
    assert {"first_solve", "solve_10", "hard_1", "no_hint_5", "persistent", "streak_3", "streak_7"} <= set(codes)
    assert "solve_25" not in codes and "first_try_5" not in codes


@pytest.fixture
def db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'g.db'}")
    _sqlite_savepoint_fix(engine)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _user(db):
    u = User(username=f"u{uuid.uuid4().hex[:6]}", email=f"{uuid.uuid4().hex[:6]}@x.io", hashed_password="x",
             role="Student")
    db.add(u)
    db.flush()
    return u


def _problem(db, difficulty="easy", status="published"):
    p = Problem(slug=f"p-{uuid.uuid4().hex[:6]}", title="P", statement_md="s", difficulty=difficulty,
                reference_solution="print(1)", status=status)
    db.add(p)
    db.flush()
    return p


def _ac(db, user, problem, when: datetime, flagged=False):
    s = Submission(user_id=user.id, problem_id=problem.id, code="print(1)", status="done", verdict="AC",
                   created_at=when, flagged=flagged)
    db.add(s)
    db.flush()
    reward = award_for_accepted(db, s, problem)
    db.commit()
    return reward


def _vn(day: date, hour=20) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=clock.local_tz())


def test_award_is_once_per_problem_and_idempotent(db):
    user, problem = _user(db), _problem(db, "medium")
    first = _ac(db, user, problem, _vn(D))
    assert first["first_solve"] and first["coins"] == 20
    assert {b["code"] for b in first["badges"]} == {"first_solve"}
    second = _ac(db, user, problem, _vn(D, 21))
    assert second["first_solve"] is False and second["coins"] == 0
    total = db.execute(select(func.sum(CoinTransaction.amount))).scalar()
    assert total == 20


def test_hints_reduce_coins(db):
    user, problem = _user(db), _problem(db, "hard")
    s = Submission(user_id=user.id, problem_id=problem.id, code="x", status="done", verdict="WA", created_at=_vn(D))
    db.add(s)
    db.flush()
    db.add_all([HintRequest(submission_id=s.id, user_id=user.id, problem_id=problem.id, level=lv, content="h")
                for lv in (1, 2)])
    db.flush()
    assert _ac(db, user, problem, _vn(D, 21))["coins"] == 20  # 40 x 50%


def test_daily_cap_and_streak_over_days(db, monkeypatch):
    monkeypatch.setattr(settings, "practice_daily_coin_cap", 30)
    user = _user(db)
    rewards = [_ac(db, user, _problem(db, "medium"), _vn(D, 9 + i)) for i in range(3)]
    assert [r["coins"] for r in rewards] == [20, 10, 0]
    assert rewards[1]["capped"] and rewards[2]["capped"]
    assert rewards[2]["streak"]["current"] == 1

    day2 = _ac(db, user, _problem(db, "easy"), _vn(D + timedelta(days=1)))
    assert day2["streak"] == {"current": 2, "longest": 2, "extended": True} and day2["coins"] == 10
    day3 = _ac(db, user, _problem(db, "easy"), _vn(D + timedelta(days=2)))
    assert day3["streak"]["current"] == 3 and day3["bonus"] == 15  # 3-day milestone, outside the daily cap
    assert any(b["code"] == "streak_3" for b in day3["badges"])

    gap = _ac(db, user, _problem(db, "easy"), _vn(D + timedelta(days=5)))
    assert gap["streak"] == {"current": 1, "longest": 3, "extended": True} and gap["bonus"] == 0


def test_flagged_or_unpublished_earn_nothing(db):
    user = _user(db)
    assert _ac(db, user, _problem(db), _vn(D), flagged=True)["blocked"] == "flagged"
    assert _ac(db, user, _problem(db, status="draft"), _vn(D))["blocked"] == "unpublished"
    assert db.execute(select(func.count()).select_from(CoinTransaction)).scalar() == 0
    assert db.execute(select(func.count()).select_from(UserBadge)).scalar() == 0
