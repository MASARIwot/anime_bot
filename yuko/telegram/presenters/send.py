"""Send a turn result: escaped text, optional sticker, optional poster."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.enums import ChatAction
from aiogram.types import Message

from yuko.domain.turn import TurnResult
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.services.turn import TurnService
from yuko.telegram.presenters.escaping import prepared_text

logger = logging.getLogger(__name__)


async def send_turn_result(
    *,
    bot: Bot,
    message: Message,
    result: TurnResult,
    catalog: StickerCatalog,
    cooldown: StickerCooldown,
    turns: TurnService,
    poster_lookup=None,
) -> None:
    if result.kind == "silence" or not result.messages:
        return

    thread_id = result.thread_id or None
    send_kwargs: dict = {}
    if thread_id:
        send_kwargs["message_thread_id"] = thread_id

    mood = result.sticker_mood
    file_id = catalog.file_id_for(mood)
    if file_id and cooldown.allow(message.chat.id):
        try:
            await bot.send_sticker(message.chat.id, file_id, **send_kwargs)
            await asyncio.sleep(0.2)
        except Exception:
            logger.warning("Sticker send failed for chat %s", message.chat.id)

    if result.poster_title and poster_lookup is not None:
        try:
            anime = await poster_lookup(result.poster_title)
        except Exception:
            anime = None
        if anime and anime.get("image_url"):
            caption = prepared_text(
                f"{anime.get('title')} — {anime.get('score')}",
                already_html=False,
            )
            if anime.get("trailer_url"):
                caption += "\n" + prepared_text(str(anime["trailer_url"]), already_html=False)
            caption = caption[:1024]
            try:
                await bot.send_chat_action(message.chat.id, ChatAction.UPLOAD_PHOTO)
                await message.answer_photo(anime["image_url"], caption=caption, **send_kwargs)
            except Exception:
                logger.warning("Poster send failed for chat %s", message.chat.id)

    for outgoing in result.messages:
        if not outgoing.text:
            continue
        body = prepared_text(outgoing.text, already_html=outgoing.html)
        try:
            sent = await message.reply(
                body,
                disable_web_page_preview=outgoing.disable_preview,
                **send_kwargs,
            )
        except Exception:
            logger.warning("Reply send failed for chat %s", message.chat.id)
            continue
        if result.kind in {"reply", "fallback"} and result.user_id is not None:
            await turns.record_sent_reply(
                chat_id=message.chat.id,
                message_id=sent.message_id,
                user_id=result.user_id,
                snippet=outgoing.text,
            )
