"""Process entry for the bot: ``python -m yuko.main`` (the Docker image ``CMD``)."""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from yuko.app import RewriteRuntime, build_dispatcher, build_runtime, make_bot
from yuko.db.migrate import prepare_schema
from yuko.db.pool import create_engine, create_session_factory, dispose_engine
from yuko.integrations.models import ModelClient
from yuko.domain.gap import FeedbackNote
from yuko.services.ops import OpsNotice, OpsService
from yuko.settings import ConfigLoader
from yuko.telegram.command_scopes import register_command_scopes
from yuko.telegram.context import BotIdentity
from yuko.telegram.delivery import TelegramWatchSender
from yuko.telegram.polls import TelegramPollClient
from yuko.telegram.departure import DepartureMiddleware
from yuko.telegram.notices import send_notice
from yuko.telegram.retry_after import RetryAfterMiddleware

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


async def close_runtime(
    engine: AsyncEngine,
    models: ModelClient | None = None,
    *,
    http_session=None,
) -> None:
    from yuko.integrations.http_session import close_outbound_session

    await close_outbound_session(http_session)
    if models is not None:
        await models.aclose()
    await dispose_engine(engine)


async def _notify_startup(
    bot, config: ConfigLoader, kind: str, error: BaseException, ops: OpsService | None
) -> None:
    if ops is not None:
        notice = await ops.startup_failure(kind, error)
    else:
        from html import escape

        from yuko.services.ops import safe_error_detail

        text = (
            "<b>Обслуговування</b>\n"
            f"Подія: {escape(kind)}\n"
            f"{escape(safe_error_detail(error))}"
        )
        notice = OpsNotice(chat_id=config.maintenance_chat_id, text=text)
    await send_notice(bot, notice)


async def run() -> None:
    logging.basicConfig(level=logging.INFO)
    config = ConfigLoader.from_environment()
    bot = make_bot(config)
    engine = create_engine(config)
    models: ModelClient | None = None
    runtime: RewriteRuntime | None = None
    migration_failed = False
    try:
        try:
            await prepare_schema(engine, config.database_url)
        except Exception as exc:
            migration_failed = True
            logger.warning("Migration failed: %s", type(exc).__name__)
            await _notify_startup(bot, config, "migration_failure", exc, None)
            raise
        sessions = create_session_factory(engine)
        models = ModelClient(config)
        me = await bot.get_me()
        identity = BotIdentity(id=me.id, username=me.username or "")
        runtime = await build_runtime(config, engine, sessions, models, identity=identity)
        runtime.identity = identity

        async def _send(notice: OpsNotice) -> None:
            await send_notice(bot, notice)

        runtime.ops_service.set_sender(_send)

        async def _send_gap(note: FeedbackNote) -> None:
            await send_notice(bot, OpsNotice(chat_id=note.chat_id, text=note.text))

        runtime.gaps.set_sender(_send_gap)
        watch_sender = TelegramWatchSender(bot)
        runtime.watches.set_sender(watch_sender)
        runtime.work_reminders.set_sender(watch_sender)
        runtime.polls.set_client(TelegramPollClient(bot))
        # Inner first: RetryAfter absorbs 429 before Departure treats it as gone.
        bot.session.middleware(RetryAfterMiddleware())
        bot.session.middleware(DepartureMiddleware(runtime.ops_service))
        dispatcher = build_dispatcher(runtime)
        dispatcher["bot_identity"] = identity
        await register_command_scopes(
            bot,
            admin_ids=config.admin_ids,
            maintenance_chat_id=config.maintenance_chat_id,
        )
        logger.info("Yuko rewrite is online as @%s", identity.username)
        runtime.metrics_recorder.start()
        scheduler_task = asyncio.create_task(runtime.scheduler.run())
        try:
            await dispatcher.start_polling(bot)
        finally:
            runtime.scheduler.stop()
            scheduler_task.cancel()
            try:
                await scheduler_task
            except asyncio.CancelledError:
                pass
            await runtime.metrics_recorder.stop()
    except Exception as exc:
        logger.warning("Startup failed: %s", type(exc).__name__)
        if not migration_failed:
            await _notify_startup(bot, config, "startup_failure", exc, runtime.ops_service if runtime else None)
        raise
    finally:
        await bot.session.close()
        await close_runtime(
            engine,
            models,
            http_session=runtime.http_session if runtime is not None else None,
        )


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
