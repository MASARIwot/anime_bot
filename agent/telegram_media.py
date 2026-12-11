"""Telegram file download helpers (need a Bot instance / network access)."""

import aiohttp
from aiogram import Bot
from aiogram.types import Message

from agent.text_utils import is_image_document
from config import current_config


async def download_telegram_file(bot: Bot, file_id: str) -> tuple[bytes, str] | None:
    telegram_file = await bot.get_file(file_id)
    if not telegram_file.file_path:
        return None

    file_url = f"https://api.telegram.org/file/bot{current_config().bot_token}/{telegram_file.file_path}"
    async with aiohttp.ClientSession() as session:
        async with session.get(file_url) as response:
            response.raise_for_status()
            data = await response.read()

    file_path = telegram_file.file_path.lower()
    if file_path.endswith(".png"):
        mime_type = "image/png"
    elif file_path.endswith(".webp"):
        mime_type = "image/webp"
    else:
        mime_type = "image/jpeg"

    return data, mime_type


async def extract_target_image(bot: Bot, message: Message) -> tuple[bytes, str] | None:
    """Resolve the most relevant photo/image-document on the message or its reply."""
    if message.photo:
        return await download_telegram_file(bot, message.photo[-1].file_id)

    if is_image_document(message):
        result = await download_telegram_file(bot, message.document.file_id)
        if result and message.document.mime_type:
            return result[0], message.document.mime_type
        return result

    replied = message.reply_to_message
    if not replied:
        return None

    if replied.photo:
        return await download_telegram_file(bot, replied.photo[-1].file_id)

    if is_image_document(replied):
        result = await download_telegram_file(bot, replied.document.file_id)
        if result and replied.document.mime_type:
            return result[0], replied.document.mime_type
        return result

    return None


def extract_target_video(message: Message):
    """Return the video/animation object on the message or its reply, if any."""
    if message.video:
        return message.video
    if message.animation:
        return message.animation

    replied = message.reply_to_message
    if replied:
        if replied.video:
            return replied.video
        if replied.animation:
            return replied.animation

    return None
