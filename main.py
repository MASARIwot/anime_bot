import asyncio
import logging
from aiogram import Bot, Dispatcher
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from handlers import commands, admin, messages
from config import BOT_TOKEN

logging.basicConfig(level=logging.INFO)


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
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
