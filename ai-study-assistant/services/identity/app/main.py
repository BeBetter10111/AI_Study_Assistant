"""Identity service: accounts, sign-in, family devices, school classes and their pupils. The only reader of tokens."""
from pathlib import Path

from asa_common.schema import ensure_schema
from asa_common.service import create_app

from app.api import internal
from app.api.endpoints import auth, family, school, school_admin
from app.config import settings
from app.core import database as coredb
from app.core.security_check import enforce_jwt_secret
from app.events import consumer, relay


async def startup() -> None:
    # Fail fast: with a default/weak JWT_SECRET, anyone can forge tokens. This must run BEFORE anything else.
    enforce_jwt_secret(settings.jwt_secret, settings.app_env)
    await ensure_schema(coredb.engine, Path(__file__).resolve().parents[1] / "migrations")


app = create_app("identity", engine=lambda: coredb.engine, startup=startup,
                 background=[relay.forever, consumer.forever])
app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
app.include_router(family.router, prefix="/api/family", tags=["family"])
app.include_router(school.router, prefix="/api/school", tags=["school"])
app.include_router(school_admin.router, prefix="/api/admin/school", tags=["school-admin"])
app.include_router(internal.router, prefix="/internal/v1", include_in_schema=False)
