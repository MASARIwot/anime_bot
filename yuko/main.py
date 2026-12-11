"""Composition root for the rewrite.

The live bot still starts from the repository ``main.py``. This module can
start the rewrite process with ``python -m yuko.main``.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from yuko.app import RewriteRuntime, build_dispatcher, build_runtime, make_bot, register_command_scopes
from yuko.db.migrate import prepare_schema
from yuko.db.pool import create_engine, create_session_factory, dispose_engine
from yuko.integrations.models import ModelClient
from yuko.settings import ConfigLoader
from yuko.telegram.context import BotIdentity

logger = logging.getLogger(__name__)


async def open_runtime(
    config: ConfigLoader | None = None,
) -> tuple[ConfigLoader, AsyncEngine, async_sessionmaker[AsyncSession], ModelClient]:
    resolved = config or ConfigLoader.from_environment()
    engine = create_engine(resolved)
    await prepare_schema(engine, resolved.database_url)
    sessions = create_session_factory(engine)
    models = ModelClient(resolved)
    return resolved, engine, sessions, models


async def close_runtime(engine: AsyncEngine, models: ModelClient | None = None) -> None:
    if models is not None:
        await models.aclose()
    await dispose_engine(engine)


async def run() -> None:
    logging.basicConfig(level=logging.INFO)
    config, engine, sessions, models = await open_runtime()
    bot = make_bot(config)
    try:
        me = await bot.get_me()
        identity = BotIdentity(id=me.id, username=me.username or "")
        runtime: RewriteRuntime = await build_runtime(
            config, engine, sessions, models, identity=identity
        )
        runtime.identity = identity
        dispatcher = build_dispatcher(runtime)
        dispatcher["bot_identity"] = identity
        await register_command_scopes(bot)
        logger.info("Yuko rewrite is online as @%s", identity.username)
        await dispatcher.start_polling(bot)
    finally:
        await bot.session.close()
        await close_runtime(engine, models)


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
