"""Test doubles shared by the services' test suites. Not used by running services."""
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Optional

import httpx
from fastapi import Body, FastAPI, Header, HTTPException

from asa_common.events import CLASS_DELETED, USER_DELETED
from asa_common.internal import identity
from asa_common.principal import Principal

# What the gateway sends to the identity service (gateway/nginx.conf).
IDENTITY_PATHS = re.compile(
    r"/api/(auth/|family/(device|child-login|kid/unlock|children/[^/]+/session$)|school/class-login"
    r"|admin/school/(?!rankings))")


@dataclass
class Account:
    username: str
    email: str = ""
    full_name: Optional[str] = None
    role: str = "Student"
    password: str = ""
    pin: str = ""
    grade_level: Optional[int] = None
    textbook_series: Optional[str] = None
    parent_id: Optional[uuid.UUID] = None
    school_class_id: Optional[uuid.UUID] = None
    daily_limit_min: Optional[int] = None
    avatar: Optional[str] = None
    id: uuid.UUID = field(default_factory=uuid.uuid4)


@dataclass
class SchoolClass:
    name: str
    grade: int
    school_year: str = ""
    teacher_id: Optional[uuid.UUID] = None
    id: uuid.UUID = field(default_factory=uuid.uuid4)
    join_code: str = field(default_factory=lambda: uuid.uuid4().hex[:6].upper())


class FakeIdentity:
    """The identity service in memory: enough of its public API to set accounts up, and its private API as the
    service under test calls it. The access token is the account's id."""

    current: "FakeIdentity"       # the one made last, for helpers that only have the client

    def __init__(self) -> None:
        FakeIdentity.current = self
        self.users: Dict[uuid.UUID, Account] = {}
        self.classes: Dict[uuid.UUID, SchoolClass] = {}
        self.on_event: Optional[Callable[[str, Dict], Awaitable[None]]] = None
        self.app = FastAPI()
        self._public()
        self._internal()

    # --- set-up from Python ---
    def add(self, username: str, **fields: Any) -> Account:
        account = Account(username=username, **fields)
        self.users[account.id] = account
        return account

    def named(self, username: str) -> Account:
        return next(u for u in self.users.values() if u.username == username)

    def headers(self, account: Account) -> Dict[str, str]:
        return {"Authorization": f"Bearer {account.id}"}

    # --- shapes ---
    def principal(self, account: Account) -> Dict:
        root = account.parent_id or account.id
        family = [u.id for u in self.users.values() if root in (u.id, u.parent_id)]
        fields = {n: getattr(account, n) for n in Principal.model_fields if n != "family_ids"}
        return Principal(**fields, family_ids=family).model_dump(mode="json")

    def _student(self, u: Account) -> Dict:
        return {"id": str(u.id), "name": u.full_name or u.username, "avatar": u.avatar,
                "class_id": str(u.school_class_id), "parent_linked": u.parent_id is not None, "locked": False}

    def _class(self, c: SchoolClass) -> Dict:
        pupils = sorted((u for u in self.users.values() if u.school_class_id == c.id), key=lambda u: u.full_name or "")
        return {"id": str(c.id), "name": c.name, "grade": c.grade, "school_year": c.school_year,
                "join_code": c.join_code, "teacher": None, "student_count": len(pupils), "max_students": 45,
                "students": [self._student(u) for u in pupils]}

    def _user(self, raw: Any) -> Account:
        try:
            return self.users[uuid.UUID(str(raw))]
        except (KeyError, ValueError) as exc:
            raise HTTPException(404, "Child not found.") from exc

    def _child(self, child_id: str, parent_id: Any) -> Account:
        child = self._user(child_id)
        if str(child.parent_id) != str(parent_id):
            raise HTTPException(404, "Child not found.")
        return child

    def _caller(self, authorization: str) -> Account:
        try:
            return self.users[uuid.UUID(authorization.removeprefix("Bearer "))]
        except (KeyError, ValueError) as exc:
            raise HTTPException(401, "invalid credentials.") from exc

    async def _emit(self, kind: str, **payload: str) -> None:
        if self.on_event is not None:
            await self.on_event(kind, payload)

    # --- public API ---
    def _public(self) -> None:
        app = self.app

        @app.post("/api/auth/register", status_code=201)
        async def register(body: Dict = Body()):
            if any(u.username == body["username"] for u in self.users.values()):
                raise HTTPException(409, "taken")
            known = {k: v for k, v in body.items() if k in Account.__dataclass_fields__}
            return {"access_token": str(self.add(**known).id)}

        @app.post("/api/auth/login")
        async def login(body: Dict = Body()):
            for u in self.users.values():
                if body["identifier"] in (u.username, u.email) and body["password"] == u.password:
                    return {"access_token": str(u.id)}
            raise HTTPException(401, "wrong")

        def me_out(u: Account) -> Dict:
            return {**self.principal(u), "email": u.email, "is_child": u.parent_id is not None}

        @app.get("/api/auth/me")
        async def me(authorization: str = Header(default="")):
            return me_out(self._caller(authorization))

        @app.patch("/api/auth/me")
        async def patch_me(body: Dict = Body(), authorization: str = Header(default="")):
            user = self._caller(authorization)
            for key, value in body.items():
                setattr(user, key, value)
            return me_out(user)

        @app.post("/api/family/children/{child_id}/session")
        async def session(child_id: str, authorization: str = Header(default="")):
            return {"access_token": str(self._child(child_id, self._caller(authorization).id).id)}

        @app.post("/api/admin/school/teachers", status_code=201)
        async def add_teacher(body: Dict = Body()):
            return {"id": str(self.add(username=body["email"], role="Teacher", **body).id)}

        @app.post("/api/admin/school/classes", status_code=201)
        async def add_class(body: Dict = Body()):
            cls = SchoolClass(body["name"], body["grade"], body.get("school_year", ""),
                              uuid.UUID(body["teacher_id"]) if body.get("teacher_id") else None)
            self.classes[cls.id] = cls
            return self._class(cls)

        @app.patch("/api/admin/school/classes/{class_id}")
        async def patch_class(class_id: uuid.UUID, body: Dict = Body()):
            self.classes[class_id].teacher_id = uuid.UUID(body["teacher_id"])
            return self._class(self.classes[class_id])

        @app.post("/api/admin/school/classes/{class_id}/students", status_code=201)
        async def add_student(class_id: uuid.UUID, body: Dict = Body()):
            return self._student(self.add(
                f"hs_{uuid.uuid4().hex[:12]}", full_name=body["name"], avatar=body["avatar"], pin=body["pin"],
                grade_level=self.classes[class_id].grade, school_class_id=class_id))

        @app.delete("/api/admin/school/{kind}/{ident}", status_code=204)
        async def delete(kind: str, ident: uuid.UUID):
            if kind == "classes":
                del self.classes[ident]
                await self._emit(CLASS_DELETED, class_id=str(ident))
            else:
                del self.users[ident]
                await self._emit(USER_DELETED, user_id=str(ident))

        @app.post("/api/school/class-login/profiles")
        async def profiles(body: Dict = Body()):
            cls = next(c for c in self.classes.values() if c.join_code == body["class_code"])
            return self._class(cls)

        @app.post("/api/school/class-login")
        async def class_login(body: Dict = Body()):
            pupil = self._user(body["student_id"])
            if pupil.pin != body["pin"]:
                raise HTTPException(401, "wrong PIN")
            return {"access_token": str(pupil.id)}

    # --- private API ---
    def _internal(self) -> None:
        app = self.app

        @app.post("/internal/v1/principal")
        async def principal(body: Dict = Body()):
            try:
                return {"valid": True, "principal": self.principal(self.users[uuid.UUID(body["token"])])}
            except (KeyError, ValueError):
                return {"valid": False}

        @app.post("/internal/v1/users")
        async def users(body: Dict = Body()):
            return {"users": [self.principal(self.users[uuid.UUID(i)]) for i in body["ids"]
                              if uuid.UUID(i) in self.users]}

        @app.get("/internal/v1/children")
        async def children(parent_id: uuid.UUID):
            return {"children": [self.principal(u) for u in self.users.values() if u.parent_id == parent_id]}

        @app.post("/internal/v1/children/link")
        async def link(body: Dict = Body()):
            pupil = self._user(body["student_id"])
            cls = self.classes.get(pupil.school_class_id)
            if cls is None or cls.join_code != body["class_code"]:
                raise HTTPException(404, "Mã lớp chưa đúng.")
            if pupil.pin != body["pin"]:
                raise HTTPException(401, "Mã PIN chưa đúng rồi. Bé thử lại nhé!", headers={"X-Rejected": "user"})
            if pupil.parent_id not in (None, uuid.UUID(body["parent_id"])):
                raise HTTPException(409, "Bé đã được liên kết với một phụ huynh khác. Hãy liên hệ nhà trường.")
            pupil.parent_id = uuid.UUID(body["parent_id"])
            return self.principal(pupil)

        @app.patch("/internal/v1/children/{child_id}")
        async def limit(child_id: str, body: Dict = Body()):
            child = self._child(child_id, body["parent_id"])
            child.daily_limit_min = body["daily_limit_min"]
            return self.principal(child)

        @app.delete("/internal/v1/children/{child_id}")
        async def unlink(child_id: str, parent_id: str):
            child = self._child(child_id, parent_id)
            child.parent_id = child.daily_limit_min = None
            return {}

        @app.get("/internal/v1/classes")
        async def classes(teacher_id: Optional[uuid.UUID] = None, class_id: Optional[uuid.UUID] = None,
                          school_year: Optional[str] = None, grade: Optional[int] = None):
            found = [c for c in self.classes.values()
                     if (teacher_id is None or c.teacher_id == teacher_id) and (class_id is None or c.id == class_id)
                     and (school_year is None or c.school_year == school_year) and (grade is None or c.grade == grade)]
            return {"classes": [self._class(c) for c in sorted(found, key=lambda c: (c.grade, c.name))]}


class _Gateway(httpx.AsyncBaseTransport):
    """Sends the identity service's public paths to the fake and everything else to the service under test."""

    def __init__(self, service: Any, fake: FakeIdentity):
        self._service, self._identity = httpx.ASGITransport(app=service), httpx.ASGITransport(app=fake.app)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        target = self._identity if IDENTITY_PATHS.match(request.url.path) else self._service
        return await target.handle_async_request(request)


def gateway_client(service: Any, fake: FakeIdentity) -> httpx.AsyncClient:
    """A client for ``service`` whose signed-in users live in ``fake``. Reset ``identity.transport`` afterwards."""
    identity.transport = httpx.ASGITransport(app=fake.app)
    return httpx.AsyncClient(transport=_Gateway(service, fake), base_url="http://test")


def redis_for_events():
    """Redis for the tests of the event consumer: in memory, or the (empty!) server named by TEST_REDIS_URL."""
    import fakeredis.aioredis
    import redis.asyncio as aioredis

    if url := os.environ.get("TEST_REDIS_URL"):
        return aioredis.from_url(url, decode_responses=True)

    class FakeRedis(fakeredis.aioredis.FakeRedis):
        """fakeredis leaves the age and the number of deliveries out of XPENDING."""

        def __init__(self, **options):
            super().__init__(**options)
            self.deliveries: Dict[tuple, tuple] = {}

        def _delivered(self, group, messages):
            for message_id, _ in messages:
                count = self.deliveries.get((group, message_id), (0, 0))[0]
                self.deliveries[group, message_id] = count + 1, time.monotonic()

        async def xreadgroup(self, groupname, *args, **options):
            answer = await super().xreadgroup(groupname, *args, **options)
            for _, messages in answer or []:
                self._delivered(groupname, messages)
            return answer

        async def xclaim(self, name, groupname, *args, **options):
            messages = await super().xclaim(name, groupname, *args, **options)
            self._delivered(groupname, messages)
            return messages

        async def xpending_range(self, name, groupname, *args, **options):
            found = []
            for entry in await super().xpending_range(name, groupname, *args, **options):
                count, at = self.deliveries[groupname, entry["message_id"]]
                found.append({**entry, "times_delivered": count, "time_since_delivered": (time.monotonic() - at) * 1000})
            return found

    return FakeRedis(decode_responses=True)
