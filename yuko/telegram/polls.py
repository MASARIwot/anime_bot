"""Send native Telegram polls. Services stay free of bot objects."""

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.types import InputPollOption

logger = logging.getLogger(__name__)


class TelegramPollClient:
    """Injected Telegram poll sender. Prefers non-anonymous polls."""

    def __init__(self, bot: Bot) -> None:
        self._bot = bot

    async def send_poll(
        self,
        *,
        chat_id: int,
        question: str,
        options: tuple[str, ...],
        thread_id: int = 0,
        is_anonymous: bool = False,
        reply_to_message_id: int | None = None,
    ) -> int:
        kwargs: dict = {
            "chat_id": chat_id,
            "question": question,
            "options": [InputPollOption(text=option) for option in options],
            "is_anonymous": is_anonymous,
        }
        if thread_id:
            kwargs["message_thread_id"] = thread_id
        if reply_to_message_id:
            kwargs["reply_to_message_id"] = reply_to_message_id
        try:
            sent = await self._bot.send_poll(**kwargs)
        except Exception:
            if is_anonymous:
                raise
            logger.info("Non-anonymous poll failed in chat %s; retrying anonymous", chat_id)
            kwargs["is_anonymous"] = True
            sent = await self._bot.send_poll(**kwargs)
        return int(sent.message_id)
