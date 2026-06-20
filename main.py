import asyncio
import logging
import contextlib
from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from handlers import commands, admin, messages
from config import BOT_TOKEN, HEALTHCHECK_HOST, HEALTHCHECK_PORT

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
    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML)
    )
    dp = Dispatcher()

    dp.include_router(commands.router)
    dp.include_router(admin.router)
    dp.include_router(messages.router)  # must be last — catches all messages

    print("Yuko is online 🌸")
    health_task = asyncio.create_task(run_health_server())
    try:
        await dp.start_polling(bot)
    finally:
        health_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await health_task
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
