from minio import Minio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import settings

# pool_pre_ping: after a Postgres restart every pooled connection is dead; test each one before use and replace it
# instead of failing the request with "connection is closed". pool_recycle bounds the age of idle connections.
engine = create_async_engine(settings.database_url, echo=False, pool_pre_ping=True, pool_recycle=1800)
async_session = async_sessionmaker(engine, expire_on_commit=False)

minio_client = Minio(
    settings.minio_endpoint,
    access_key=settings.minio_root_user,
    secret_key=settings.minio_root_password,
    secure=False,
)
