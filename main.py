import asyncio
import contextlib
import logging
import signal

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiohttp import web

from config import BOT_TOKEN, HEALTHCHECK_HOST, HEALTHCHECK_PORT
from handlers import admin, commands, messages
from services.db import init_db

logging.basicConfig(level=logging.INFO)


async def _health(_request: web.Request) -> web.Response:
    return web.json_response({"status": "ok"})


async def run_health_server() -> None:
    app = web.Application()
    app.router.add_get("/", _health)
    app.router.add_get("/health", _health)
    app.router.add_get("/healthz", _health)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, HEALTHCHECK_HOST, HEALTHCHECK_PORT)
    await site.start()
    logging.info("Health server listening on %s:%s", HEALTHCHECK_HOST, HEALTHCHECK_PORT)

    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()


async def main():
    await init_db()

    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()

    dp.include_router(commands.router)
    dp.include_router(admin.router)
    dp.include_router(messages.router)  # must be last — catches all messages

    me = await bot.get_me()
    logging.info("Yuko is online as @%s (%s)", me.username, me.id)

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    for sig in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop_event.set)

    health_task = asyncio.create_task(run_health_server())
    polling_task = asyncio.create_task(
        dp.start_polling(bot, handle_signals=False, close_bot_session=False)
    )
    stop_task = asyncio.create_task(stop_event.wait())

    try:
        done, _ = await asyncio.wait(
            {polling_task, stop_task},
            return_when=asyncio.FIRST_COMPLETED,
        )

        if stop_event.is_set() and not polling_task.done():
            logging.info("Shutdown signal received. Stopping polling...")
            await dp.stop_polling()

        if polling_task in done:
            exc = polling_task.exception()
            if exc:
                raise exc
    finally:
        stop_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await stop_task

        polling_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await polling_task

        health_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await health_task
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
