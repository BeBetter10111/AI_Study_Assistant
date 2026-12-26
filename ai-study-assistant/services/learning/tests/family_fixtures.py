"""Accounts for tests that need a child linked to a parent (kept by the fake identity service)."""
import uuid

from asa_common.testing import FakeIdentity

PW = "parentpassword1"


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


async def linked_child(client, parent, *, name="Bé An", grade_level=1, textbook_series=None, avatar="🐰",
                       pin="1234", daily_limit_min=None) -> dict:
    """A child account already linked to ``parent``; returns it as ``GET /api/family/children`` lists it."""
    parent_id = uuid.UUID((await client.get("/api/auth/me", headers=parent)).json()["id"])
    child = FakeIdentity.current.add(
        f"hs_{uuid.uuid4().hex[:12]}", full_name=name, grade_level=grade_level, textbook_series=textbook_series,
        parent_id=parent_id, pin=pin, avatar=avatar, daily_limit_min=daily_limit_min)
    listed = (await client.get("/api/family/children", headers=parent)).json()
    return next(c for c in listed if c["id"] == str(child.id))


async def school_with_pupil(client, *, name="Bé An", pin="1234"):
    """A grade-1 class with one pupil."""
    cls = (await client.post("/api/admin/school/classes", json={"name": "1A", "grade": 1})).json()
    student = (await client.post(f"/api/admin/school/classes/{cls['id']}/students",
                                 json={"name": name, "avatar": "🐰", "pin": pin})).json()
    return cls, student
