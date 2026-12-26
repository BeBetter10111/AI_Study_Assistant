"""What this service asks the identity service: children of a parent, classes and pupils, names, the safety e-mail."""
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional

from asa_common.internal import identity
from asa_common.principal import Principal
from fastapi import HTTPException, status


def display_name(user: Principal) -> str:
    return user.full_name or user.username


# --- family ----------------------------------------------------------------------------------------------------------
async def children_of(parent: Principal) -> List[Principal]:
    data = await identity.get("/internal/v1/children", params={"parent_id": str(parent.id)})
    return [Principal.model_validate(c) for c in data["children"]]


async def child_of(parent: Principal, child_id: str) -> Principal:
    for child in await children_of(parent):
        if str(child.id) == child_id.lower():
            return child
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Child not found.")


async def link_child(parent: Principal, class_code: str, student_id: str, pin: str) -> Principal:
    return Principal.model_validate(await identity.post("/internal/v1/children/link", {
        "parent_id": str(parent.id), "class_code": class_code, "student_id": student_id, "pin": pin}))


async def set_daily_limit(parent: Principal, child: Principal, minutes: Optional[int]) -> Principal:
    return Principal.model_validate(await identity.request(
        "PATCH", f"/internal/v1/children/{child.id}", json={"parent_id": str(parent.id), "daily_limit_min": minutes}))


async def unlink_child(parent: Principal, child: Principal) -> None:
    await identity.request("DELETE", f"/internal/v1/children/{child.id}", params={"parent_id": str(parent.id)})


async def mail_parent(child_id: Any, label: str, when: str) -> None:
    await identity.post("/internal/v1/safety-mail", {"child_id": str(child_id), "label": label, "when": when})


# --- school ----------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class SchoolClass:
    id: uuid.UUID
    name: str
    grade: int
    data: Dict[str, Any]      # as the web app shows it, with "students"

    @property
    def roster(self) -> List[Dict[str, Any]]:
        return [{"id": s["id"], "name": s["name"], "avatar": s["avatar"]} for s in self.data["students"]]


async def classes(**filters: Any) -> List[SchoolClass]:
    """Filters: teacher_id, class_id, school_year, grade."""
    data = await identity.get("/internal/v1/classes", params={k: str(v) for k, v in filters.items() if v is not None})
    return [SchoolClass(uuid.UUID(c["id"]), c["name"], c["grade"], c) for c in data["classes"]]


async def people(ids: Iterable[uuid.UUID]) -> Dict[uuid.UUID, Principal]:
    wanted = sorted({str(i) for i in ids})
    if not wanted:
        return {}
    data = await identity.post("/internal/v1/users", {"ids": wanted})
    return {uuid.UUID(u["id"]): Principal.model_validate(u) for u in data["users"]}
