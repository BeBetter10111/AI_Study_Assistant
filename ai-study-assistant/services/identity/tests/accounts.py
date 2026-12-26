"""Accounts for the tests, made through the API as in real use."""
import uuid

import app.core.database as coredb
from app.models import User

PW = "parentpassword1"
INTERNAL = {"Authorization": "Bearer test-identity-token"}


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


async def register(client, name, role=None, **extra):
    """(headers, id) of a new account."""
    res = await client.post("/api/auth/register", json={"username": name, "email": f"{name}@example.com",
                                                        "password": PW, **extra})
    assert res.status_code == 201, res.text
    headers = bearer(res.json()["access_token"])
    uid = (await client.get("/api/auth/me", headers=headers)).json()["id"]
    if role:
        async with coredb.async_session() as db:
            (await db.get(User, uuid.UUID(uid))).role = role
            await db.commit()
    return headers, uid


async def make_class(client, admin, name="1A", grade=1, pupils=1, teacher_id=None, pin="1234"):
    """A class and its pupils: "Bé 1", "Bé 2"... all with the same PIN."""
    res = await client.post("/api/admin/school/classes", headers=admin,
                            json={"name": name, "grade": grade, "school_year": "2026-2027", "teacher_id": teacher_id})
    assert res.status_code == 201, res.text
    cls, students = res.json(), []
    for i in range(pupils):
        res = await client.post(f"/api/admin/school/classes/{cls['id']}/students", headers=admin,
                                json={"name": f"Bé {i + 1}", "avatar": "🐰", "pin": pin})
        assert res.status_code == 201, res.text
        students.append(res.json())
    return cls, students


async def link(client, parent_id, cls, student, pin="1234"):
    return await client.post("/internal/v1/children/link", headers=INTERNAL, json={
        "parent_id": parent_id, "class_code": cls["join_code"], "student_id": student["id"], "pin": pin})
