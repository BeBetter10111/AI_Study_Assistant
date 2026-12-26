from asa_common.principal import get_current_user, require_admin, require_teacher

from app.core import database as coredb


async def get_db():
    async with coredb.async_session() as session:
        yield session


__all__ = ["get_current_user", "get_db", "require_admin", "require_teacher"]
