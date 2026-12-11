"""Deliver watch reports through Telegram. Services stay free of bot objects."""

from __future__ import annotations

import logging

from aiogram import Bot

from yuko.telegram.presenters.escaping import prepared_text

logger = logging.getLogger(__name__)


class TelegramWatchSender:
    def __init__(self, bot: Bot) -> None:
        self._bot = bot

    async def send_html(self, chat_id: int, thread_id: int, text: str) -> int:
        kwargs: dict = {"disable_web_page_preview": True}
        if thread_id:
            kwargs["message_thread_id"] = thread_id
        sent = await self._bot.send_message(
            chat_id,
            prepared_text(text, already_html=True),
            **kwargs,
        )
        return int(sent.message_id)
