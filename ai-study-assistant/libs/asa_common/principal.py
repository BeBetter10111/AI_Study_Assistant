"""Who is calling. Only the identity service reads tokens; every other service asks it and gets a ``Principal``."""
import uuid
from typing import List, Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel, ConfigDict, Field

from asa_common.internal import identity

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")
UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid credentials.", headers={"WWW-Authenticate": "Bearer"},
)


class Principal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    id: uuid.UUID
    username: str
    full_name: Optional[str] = None
    role: str = ""
    avatar: Optional[str] = None
    grade_level: Optional[int] = None         # 1-12 turns on child mode; None = adult
    textbook_series: Optional[str] = None
    parent_id: Optional[uuid.UUID] = None     # set = a child account
    school_class_id: Optional[uuid.UUID] = None
    daily_limit_min: Optional[int] = None
    # Everyone whose personal documents this user may read: the parent and all their children, the user included.
    family_ids: List[uuid.UUID] = Field(default_factory=list)


class InvalidToken(Exception):
    """Invalid, expired or revoked token."""


async def authenticate(token: str) -> Principal:
    """Raises ``InvalidToken``, or ``ServiceUnavailable`` (503) when identity cannot answer."""
    data = await identity.post("/internal/v1/principal", {"token": token})
    if not data.get("valid"):
        raise InvalidToken()
    return Principal.model_validate(data["principal"])


async def get_current_user(request: Request, token: str = Depends(oauth2_scheme)) -> Principal:
    try:
        principal = await authenticate(token)
    except InvalidToken as exc:
        raise UNAUTHORIZED from exc
    request.state.user_id = str(principal.id)    # rate limits count per user (rate_limiter.py)
    return principal


def has_role(user, role: str) -> bool:
    return (user.role or "").strip().lower() == role


def is_admin(user) -> bool:
    return has_role(user, "admin")


def is_teacher(user) -> bool:
    return has_role(user, "teacher")


async def require_admin(current_user: Principal = Depends(get_current_user)) -> Principal:
    if not is_admin(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required.")
    return current_user


async def require_teacher(current_user: Principal = Depends(get_current_user)) -> Principal:
    if not is_teacher(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Teacher role required.")
    return current_user
