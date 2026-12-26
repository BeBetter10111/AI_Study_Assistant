import uuid
from datetime import timezone

from asa_common.principal import InvalidToken, is_admin
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core import database as coredb
from app.models import User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


async def get_db():
    async with coredb.async_session() as session:
        yield session


async def user_from_token(token: str, db: AsyncSession) -> User:
    """Decode the access JWT and return the User; raise ``InvalidToken`` if it is unusable. A database error is not
    an invalid token: it must not sign people out."""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        raw_user_id = payload.get("sub")
        if raw_user_id is None:
            raise InvalidToken()
        # Tokens issued by the password reset flow (with a "purpose" claim) must not be used as access tokens.
        if payload.get("purpose") is not None:
            raise InvalidToken()
    except JWTError as exc:
        raise InvalidToken() from exc

    try:
        user_id = uuid.UUID(raw_user_id)
    except (ValueError, AttributeError, TypeError) as exc:
        raise InvalidToken() from exc

    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None:
        raise InvalidToken()

    # After a password change, all JWTs issued before that point become invalid.
    if user.password_changed_at is not None:
        changed_at = user.password_changed_at
        if changed_at.tzinfo is None:
            changed_at = changed_at.replace(tzinfo=timezone.utc)
        issued_at = payload.get("iat")
        if not isinstance(issued_at, (int, float)) or issued_at < changed_at.timestamp():
            raise InvalidToken()

    return user


async def get_current_user(
    request: Request,
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Decode the JWT (issued by /api/auth/login) and return the matching User."""
    try:
        user = await user_from_token(token, db)
    except InvalidToken as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    request.state.user_id = str(user.id)    # rate limits count per user
    return user


async def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Administrators only (Admin role). No public endpoint elevates a role: use scripts/set_role.py."""
    if not is_admin(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required.")
    return current_user
