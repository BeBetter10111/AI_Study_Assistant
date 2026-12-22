"""Parent skill report: statuses, trends, highlights (pure) and the skills section of the child report."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

import app.core.database as coredb
from app.api.security.rate_limiter import limiter
from app.kids import skill_report as sr
from app.models.models import SkillAttempt
from tests.family_fixtures import linked_child

PW = "firstpassword1"
KID = {"name": "Bé An", "pin": "1234", "avatar": "🐰", "grade_level": 2}


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)


def _rows(skill, right, wrong, code=None, current=True):
    rows = []
    if right:
        rows.append((skill, True, None, current, right))
    if wrong:
        rows.append((skill, False, code, current, wrong))
    return rows


# --- pure ------------------------------------------------------------------------------------------------------------
def test_nothing_answered():
    report = sr.build([])
    assert report.answered == 0 and report.skills == []
    assert "chưa làm bài toán hay bài tiếng Việt nào" in report.highlights[0]


def test_weak_skill_with_its_frequent_mistake_comes_first():
    report = sr.build(
        _rows("add_carry_100", 2, 6, "forgot_carry")
        + _rows("mul_table", 9, 1, "table_neighbour")
        + _rows("sub_10", 2, 0)
    )
    weak, *rest = report.skills
    assert weak.skill == "add_carry_100" and weak.status == "weak" and weak.accuracy == 25
    assert weak.top_mistake["code"] == "forgot_carry" and weak.top_mistake["count"] == 6
    assert weak.top_mistake["label"] == "quên nhớ khi cộng" and weak.top_mistake["tip"]
    statuses = {s.skill: s.status for s in report.skills}
    assert statuses == {"add_carry_100": "weak", "mul_table": "strong", "sub_10": "learning"}
    assert report.answered == 20 and report.correct == 13
    assert report.highlights[0] == "Con hay quên nhớ khi cộng (6 lần), ở phần cộng có nhớ trong phạm vi 100."
    assert any("làm tốt phần bảng nhân" in h for h in report.highlights)


def test_trend_against_the_previous_window():
    report = sr.build(
        _rows("sub_borrow_100", 2, 3, "smaller_from_larger", current=False)
        + _rows("sub_borrow_100", 9, 1, "forgot_borrow")
        + _rows("add_10", 5, 0, current=False) + _rows("add_10", 1, 3, "off_by_one")
        + _rows("mul_table", 3, 0)
    )
    by = {s.skill: s for s in report.skills}
    assert by["sub_borrow_100"].trend == "up" and by["sub_borrow_100"].previous_accuracy == 40
    assert by["add_10"].trend == "down"
    assert by["mul_table"].trend == "new"
    text = " ".join(report.highlights)
    assert "tiến bộ ở phần trừ có nhớ trong phạm vi 100: từ 40% lên 90%" in text
    assert "kém hơn trước" in text
    assert len(report.highlights) <= sr.MAX_HIGHLIGHTS


def test_unreadable_answers_are_not_counted_as_a_mistake_type():
    report = sr.build([("add_10", False, "not_a_number", True, 3)])
    assert report.skills[0].top_mistake is None


# --- endpoint --------------------------------------------------------------------------------------------------------
async def _parent_and_child(client):
    res = await client.post("/api/auth/register", json={"username": "mom", "email": "mom@example.com",
                                                          "password": PW, "full_name": "Mẹ"})
    parent = {"Authorization": f"Bearer {res.json()['access_token']}"}
    kid = await linked_child(client, parent, **KID)
    token = (await client.post(f"/api/family/children/{kid['id']}/session", headers=parent)).json()["access_token"]
    return parent, kid, {"Authorization": f"Bearer {token}"}


async def test_report_has_skills_section(app_client):
    parent, kid, child = await _parent_and_child(app_client)
    await app_client.post("/api/kids/worksheet/check", headers=child, json={"items": [
        {"q": "27 + 15", "given": "32"}, {"q": "38 + 47", "given": "75"}, {"q": "56 + 27", "given": "83"},
        {"q": "5 × 3", "given": "15"},
    ]})
    await app_client.post("/api/kids/cards/decks/mul_2", headers=child)

    # Older attempts: one in the previous window counts for the trend, one before it is ignored.
    now = datetime.now(timezone.utc)
    async with coredb.async_session() as s:
        for days_ago, ok in ((10, False), (10, False), (10, False), (30, True)):
            s.add(SkillAttempt(user_id=uuid.UUID(kid["id"]), skill="add_carry_100", question="19 + 19", given=28,
                               expected=38, is_correct=ok, error_code=None if ok else "forgot_carry",
                               source="worksheet", created_at=now - timedelta(days=days_ago)))
        await s.commit()

    skills = (await app_client.get(f"/api/family/children/{kid['id']}/report", headers=parent)).json()["skills"]
    assert skills["answered"] == 4 and skills["correct"] == 2
    first = skills["skills"][0]
    assert first["skill"] == "add_carry_100" and first["answered"] == 3 and first["correct"] == 1
    assert first["status"] == "weak" and first["top_mistake"]["code"] == "forgot_carry"
    assert first["previous_accuracy"] == 0 and first["trend"] == "up"
    assert skills["highlights"]
    assert skills["cards"] == {"total": 12, "mastered": 0, "due_today": 5, "reviewed": 0}
