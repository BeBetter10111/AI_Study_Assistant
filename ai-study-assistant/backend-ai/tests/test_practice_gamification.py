"""Streak / huy hiệu (giờ Việt Nam, idempotent) và trình độ luyện code do RL điều chỉnh."""
import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.models.models import Base, HintRequest, Problem, Submission, User, UserBadge, UserPracticeLevel
from app.practice import clock
from app.practice import level as practice_level
from app.practice.gamification import award_for_accepted, displayed_streak, earned_badges, next_streak
from app.rl.reward import compute_practice_reward
from tests.practice_fixtures import _sqlite_savepoint_fix

D = date(2026, 11, 20)


# ---- pure rules -------------------------------------------------------------------------------------------------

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


def test_practice_reward():
    assert compute_practice_reward(True, 0, 0) == 1.0
    assert compute_practice_reward(True, 1, 1) == pytest.approx(0.68)
    assert compute_practice_reward(True, 9, 3) == 0.0                 # solved by brute force with every hint
    assert compute_practice_reward(False, 0, 0) == 0.0
    with pytest.raises(ValueError):
        compute_practice_reward(True, -1, 0)


@pytest.mark.parametrize("level,problem,reward,expected", [
    (0, 0, 1.0, 1),   # solved at level cleanly -> promote
    (1, 0, 1.0, 1),   # an easier problem proves nothing -> stay
    (1, 2, 1.0, 2),   # harder problem solved -> promote
    (1, 1, 0.5, 1),   # middling -> stay
    (1, 1, 0.0, 0),   # stuck at level -> demote
    (1, 2, 0.0, 1),   # stuck on a harder problem is normal -> stay
    (2, 2, 1.0, 2),   # already at the top
])
def test_level_decision(level, problem, reward, expected):
    assert practice_level.decide(level, problem, reward) == expected


# ---- with a database --------------------------------------------------------------------------------------------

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


def _vn(day: date, hour=20) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=clock.local_tz())


def _submit(db, user, problem, verdict, when, flagged=False):
    s = Submission(user_id=user.id, problem_id=problem.id, code="print(1)", status="done", verdict=verdict,
                   created_at=when, flagged=flagged)
    db.add(s)
    db.flush()
    return s


def _ac(db, user, problem, when, flagged=False):
    s = _submit(db, user, problem, "AC", when, flagged)
    reward = award_for_accepted(db, s, problem)
    db.commit()
    return reward


def test_award_is_once_per_problem(db):
    user, problem = _user(db), _problem(db, "medium")
    first = _ac(db, user, problem, _vn(D))
    assert first["first_solve"] and {b["code"] for b in first["badges"]} == {"first_solve"}
    assert "coins" not in first
    second = _ac(db, user, problem, _vn(D, 21))
    assert second["first_solve"] is False and second["badges"] == []


def test_streak_over_days_and_badges(db):
    user = _user(db)
    assert _ac(db, user, _problem(db), _vn(D))["streak"]["current"] == 1
    assert _ac(db, user, _problem(db), _vn(D, 22))["streak"] == {"current": 1, "longest": 1, "extended": False}
    assert _ac(db, user, _problem(db), _vn(D + timedelta(days=1)))["streak"]["current"] == 2
    day3 = _ac(db, user, _problem(db), _vn(D + timedelta(days=2)))
    assert day3["streak"]["current"] == 3 and any(b["code"] == "streak_3" for b in day3["badges"])
    gap = _ac(db, user, _problem(db), _vn(D + timedelta(days=5)))
    assert gap["streak"] == {"current": 1, "longest": 3, "extended": True}


def test_flagged_or_unpublished_count_for_nothing(db):
    user = _user(db)
    assert _ac(db, user, _problem(db), _vn(D), flagged=True)["blocked"] == "flagged"
    assert _ac(db, user, _problem(db, status="draft"), _vn(D))["blocked"] == "unpublished"
    assert db.execute(select(func.count()).select_from(UserBadge)).scalar() == 0


def test_level_promotes_on_clean_solve_and_counts_hints(db):
    user = _user(db)
    easy = _problem(db, "easy")
    s = _submit(db, user, easy, "AC", _vn(D))
    change = practice_level.update_after_verdict(db, s, easy, first_solve=True)
    assert change == {"signal": "solved", "reward": 1.0, "before": "easy", "after": "medium", "changed": True}

    medium = _problem(db, "medium")
    w = _submit(db, user, medium, "WA", _vn(D, 21))
    db.add(HintRequest(submission_id=w.id, user_id=user.id, problem_id=medium.id, level=2, content="h"))
    s = _submit(db, user, medium, "AC", _vn(D, 22))
    change = practice_level.update_after_verdict(db, s, medium, first_solve=True)
    assert change["reward"] == pytest.approx(0.48) and change["changed"] is False  # 1 wrong + 2 hint levels


def test_level_demotes_once_when_stuck(db):
    user = _user(db)
    db.add(UserPracticeLevel(user_id=user.id, difficulty_index=1))
    medium = _problem(db, "medium")
    changes = [practice_level.update_after_verdict(db, _submit(db, user, medium, v, _vn(D, 10 + i)), medium,
                                                   first_solve=False)
               for i, v in enumerate(["WA", "CE", "TLE", "WA", "RE"])]
    assert changes[:3] == [None, None, None]            # CE does not count as a wrong attempt
    assert changes[3]["signal"] == "stuck" and changes[3]["after"] == "easy"
    assert changes[4] is None                           # counted once per problem
    state = db.get(UserPracticeLevel, user.id)
    assert json.loads(state.stuck_problems_json) == [str(medium.id)]


def test_level_ignores_drafts_and_flagged(db):
    user = _user(db)
    draft = _problem(db, status="draft")
    assert practice_level.update_after_verdict(db, _submit(db, user, draft, "AC", _vn(D)), draft,
                                               first_solve=True) is None
    pub = _problem(db)
    assert practice_level.update_after_verdict(db, _submit(db, user, pub, "AC", _vn(D), flagged=True), pub,
                                               first_solve=True) is None
