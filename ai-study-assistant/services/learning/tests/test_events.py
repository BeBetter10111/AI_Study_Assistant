"""Deleting a pupil, a teacher or a class in the identity service cleans up here."""
import uuid

import pytest
from sqlalchemy import func, select

import app.core.database as coredb
from app import models
from tests.test_school_api import _pupil
from tests.test_school_photo import RIGHT, FakeMinio, _hand_in, _setup

PERSONAL = ("KidProfile", "KidActivity", "SkillAttempt", "Flashcard", "KidReward", "EloRating", "SafetyAlert", "DrillRun",
            "ClassExamAttempt", "ClassExamPaper", "ClassExamAdvice")


@pytest.fixture(autouse=True)
def storage(monkeypatch, no_rate_limit):
    fake = FakeMinio()
    monkeypatch.setattr(coredb, "minio_client", fake)
    return fake


async def _count(name):
    async with coredb.async_session() as db:
        return await db.scalar(select(func.count()).select_from(getattr(models, name)))


async def _fill(user_id):
    """One row about ``user_id`` in every table that is not filled by handing in a test."""
    uid = uuid.UUID(user_id)
    today = models._utcnow().date()
    async with coredb.async_session() as db:
        db.add_all([
            models.KidActivity(user_id=uid, day=today), models.SafetyAlert(child_id=uid, category="abuse"),
            models.SkillAttempt(user_id=uid, skill="add_10", question="1 + 1", expected=2, is_correct=True),
            models.KidReward(user_id=uid, code="combo_5"), models.DrillRun(user_id=uid, deck="d", correct=1, answered=1),
            models.Flashcard(user_id=uid, front="1 + 1", source="mistake", due_on=today),
            models.EloRating(kind="u", key=f"{uid}:m1_dem")])
        await db.commit()


async def test_deleting_a_pupil_removes_everything_about_them_only(app_client, storage):
    w = await _setup(app_client)
    await app_client.post(f"/api/school/exams/{w.exam}/submit", headers=w.pupil, json={"answers": RIGHT})
    await _hand_in(app_client, w)
    other, other_student = await _pupil(app_client, w.cls, 1)
    await app_client.post(f"/api/school/exams/{w.exam}/submit", headers=other, json={"answers": RIGHT})
    for student in (w.student, other_student):
        await _fill(student["id"])
    assert storage.objects
    before = {name: await _count(name) for name in PERSONAL}

    res = await app_client.delete(f"/api/admin/school/students/{w.student['id']}", headers=w.admin)
    assert res.status_code == 204
    after = {name: await _count(name) for name in PERSONAL}
    assert after == {**{name: 1 for name in PERSONAL}, "ClassExamPaper": 0}, before
    assert storage.objects == {}


async def test_deleting_a_teacher_keeps_the_tests(app_client, accounts):
    w = await _setup(app_client)
    teacher = next(u for u in accounts.users.values() if u.role == "Teacher")
    await app_client.delete(f"/api/admin/school/teachers/{teacher.id}", headers=w.admin)
    async with coredb.async_session() as db:
        exam = await db.get(models.ClassExam, uuid.UUID(w.exam))
        assert exam.teacher_id is None


async def test_deleting_a_class_removes_its_tests(app_client, storage):
    w = await _setup(app_client)
    await app_client.post(f"/api/school/exams/{w.exam}/submit", headers=w.pupil, json={"answers": RIGHT})
    await _hand_in(app_client, w)
    await app_client.delete(f"/api/admin/school/classes/{w.cls['id']}", headers=w.admin)
    for name in ("ClassExam", "ClassExamAttempt", "ClassExamPaper", "ClassExamAdvice"):
        assert await _count(name) == 0, name
    assert storage.objects == {} and await _count("KidProfile") == 1      # the stars stay the pupil's
