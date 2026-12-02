from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

# Supabase's transaction pooler (port 6543) does not support prepared statements.
CONNECT_ARGS = {"statement_cache_size": 0} if settings.database_url.startswith("postgresql+asyncpg") else {}

engine = create_async_engine(settings.database_url, pool_pre_ping=True, connect_args=CONNECT_ARGS)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session
