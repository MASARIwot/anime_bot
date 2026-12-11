import asyncio
import logging
import random
from contextlib import asynccontextmanager

from aiogram import Bot, Router
from aiogram.enums import ChatAction
from aiogram.types import Message

from agent import runtime_state
from agent.graph import graph
from agent.text_utils import extract_message_text, should_send_anime_image
from config import AppConfig
from services.anime import build_airing_keyboard, search_anime

logger = logging.getLogger(__name__)

router = Router()


@asynccontextmanager
async def typing(bot: Bot, chat_id: int):
    """Show typing indicator continuously until the context exits."""
    stop = asyncio.Event()

    async def _keep_typing():
        while not stop.is_set():
            try:
                await bot.send_chat_action(chat_id, ChatAction.TYPING)
            except Exception as e:
                logger.debug("[typing] error: %s", e)
            await asyncio.sleep(4)

    await bot.send_chat_action(chat_id, ChatAction.TYPING)
    task = asyncio.create_task(_keep_typing())
    try:
        yield
    finally:
        stop.set()
        task.cancel()


@router.message()
async def handle_message(message: Message, bot: Bot, app_config: AppConfig):
    text = extract_message_text(message)
    if not text:
        return

    user_id = message.from_user.id
    bot_info = await bot.get_me()
    username = message.from_user.first_name or f"user{user_id}"

    state = {
        "message": message,
        "bot": bot,
        "bot_id": bot_info.id,
        "user_id": user_id,
        "chat_id": message.chat.id,
        "username": username,
        "app_config": app_config,
    }

    async with typing(bot, message.chat.id):
        result = await graph.ainvoke(state)

    nudge = result.get("nudge")
    if nudge:
        await message.reply(nudge)
        if random.random() >= 0.7:
            await message.answer_sticker(app_config.stickers["kso"])
        return

    response = result.get("response") or {}
    if not response.get("text") and not response.get("sticker"):
        return

    sticker_key = response.get("sticker")
    if (
        sticker_key
        and sticker_key in app_config.stickers
        and runtime_state.can_send_sticker(message.chat.id, app_config.sticker_cooldown_seconds)
    ):
        await message.answer_sticker(app_config.stickers[sticker_key])
        await asyncio.sleep(0.6)

    anime_title = response.get("anime_image")
    if anime_title and should_send_anime_image(text, result.get("anime_context")):
        anime = await search_anime(anime_title)
        if anime and anime.get("image_url"):
            caption = f"<b>{anime['title']}</b> — ⭐ {anime['score']}"
            if anime.get("trailer_url"):
                caption += f"\n\n🎬 Трейлер: {anime['trailer_url']}"
            await message.answer_photo(anime["image_url"], caption=caption)

    if response.get("text"):
        keyboard = (
            build_airing_keyboard(result["airing_shows"])
            if result.get("airing_shows")
            else None
        )
        sent = await message.reply(response["text"], reply_markup=keyboard)
        runtime_state.remember_bot_message(sent.message_id, response["text"][:100])
        runtime_state.mark_reply(message.chat.id)
