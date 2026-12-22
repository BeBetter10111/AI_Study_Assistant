"""Helpers for tests that need a child linked to a parent.

Parents no longer create child accounts: the school admin makes pupil accounts and a parent links one
(``POST /api/family/children/link``). Tests about linking itself go through the admin + link API
(``school_with_pupil``); tests that only need *some* linked child, of any grade or textbook series, use
``linked_child``, which writes the account a link leaves behind (``parent_id`` set) straight to the database.
"""
import uuid

import app.core.database as coredb
from app.api.endpoints.auth import pwd_context
from app.models.models import User

PW = "parentpassword1"


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


async def user_id(client, headers) -> str:
    return (await client.get("/api/auth/me", headers=headers)).json()["id"]


async def linked_child(client, parent, *, name="Bé An", grade_level=1, textbook_series=None, avatar="🐰",
                       pin="1234", daily_limit_min=None) -> dict:
    """A child account already linked to ``parent``; returns it as ``GET /api/family/children`` lists it."""
    parent_id = uuid.UUID(await user_id(client, parent))
    cid = uuid.uuid4()
    async with coredb.async_session() as s:
        s.add(User(id=cid, username=f"hs_{cid.hex[:12]}", full_name=name, email=f"{cid.hex}@student.invalid",
                   hashed_password=pwd_context.hash(uuid.uuid4().hex), role="Student", grade_level=grade_level,
                   textbook_series=textbook_series, parent_id=parent_id, pin_hash=pwd_context.hash(pin),
                   pin_failed=0, avatar=avatar, daily_limit_min=daily_limit_min, kid_stars=0))
        await s.commit()
    listed = (await client.get("/api/family/children", headers=parent)).json()
    return next(c for c in listed if c["id"] == str(cid))


async def set_series(child_id: str, series) -> None:
    """Parents no longer edit a child's profile; tests change the textbook series directly."""
    async with coredb.async_session() as s:
        user = await s.get(User, uuid.UUID(child_id))
        user.textbook_series = series
        await s.commit()


async def make_admin(client, name="admin"):
    res = await client.post("/api/auth/register", json={"username": name, "email": f"{name}@example.com",
                                                        "password": PW})
    assert res.status_code == 201, res.text
    headers = bearer(res.json()["access_token"])
    async with coredb.async_session() as s:
        user = await s.get(User, uuid.UUID(await user_id(client, headers)))
        user.role = "Admin"
        await s.commit()
    return headers


async def school_with_pupil(client, *, name="Bé An", pin="1234", pupils=1):
    """Admin, a grade-1 class and ``pupils`` pupil accounts (the first one called ``name`` with ``pin``)."""
    admin = await make_admin(client)
    c = await client.post("/api/admin/school/classes", headers=admin, json={"name": "1A", "grade": 1})
    assert c.status_code == 201, c.text
    cls = c.json()
    students = []
    for i in range(pupils):
        r = await client.post(f"/api/admin/school/classes/{cls['id']}/students", headers=admin,
                              json={"name": name if i == 0 else f"Bé {i + 1}", "avatar": "🐰",
                                    "pin": pin if i == 0 else f"{2000 + i}"})
        assert r.status_code == 201, r.text
        students.append(r.json())
    return admin, cls, students
