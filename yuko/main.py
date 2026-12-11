"""Composition root for the rewrite.

The live bot still starts from the repository ``main.py``. This module
prepares settings, the pool, and migrations for later steps.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from yuko.db.migrate import prepare_schema
from yuko.db.pool import create_engine, create_session_factory, dispose_engine
from yuko.integrations.models import ModelClient
from yuko.settings import Settings, load_settings


async def open_runtime(
    settings: Settings | None = None,
) -> tuple[Settings, AsyncEngine, async_sessionmaker[AsyncSession], ModelClient]:
    resolved = settings or load_settings()
    engine = create_engine(resolved)
    await prepare_schema(engine, resolved.database_url)
    sessions = create_session_factory(engine)
    models = ModelClient(resolved)
    return resolved, engine, sessions, models


async def close_runtime(engine: AsyncEngine, models: ModelClient | None = None) -> None:
    if models is not None:
        await models.aclose()
    await dispose_engine(engine)
