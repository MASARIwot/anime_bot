"""SQLAlchemy 2 async engine and connection pool."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from yuko.settings import ConfigLoader


def create_engine(config: ConfigLoader) -> AsyncEngine:
    """Open the async engine and connection pool for this process."""
    return create_async_engine(
        config.sqlalchemy_url,
        pool_size=config.db_pool_size,
        max_overflow=config.db_max_overflow,
        pool_pre_ping=True,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def dispose_engine(engine: AsyncEngine) -> None:
    await engine.dispose()
