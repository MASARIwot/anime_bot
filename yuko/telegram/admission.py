"""Telegram side of ``TurnAdmission``: typing cue + vision media, only for answered turns."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.enums import ChatAction
from aiogram.types import Message

from yuko.domain.turn import TurnRequest
from yuko.services.turn import wants_nearby_media
from yuko.telegram.context import apply_prepared_media
from yuko.telegram.media import MessageMedia, PreparedMedia, RecentMediaCache
from yuko.telegram.presenters.send import show_draft

logger = logging.getLogger(__name__)

# Telegram clears a chat action after about five seconds.
_ACTION_REFRESH_SECONDS = 4.0


class TypingIndicator:
    """Keeps «друкує…» alive in one chat until ``stop``."""

    def __init__(self, bot: Bot, chat_id: int) -> None:
        self._bot = bot
        self._chat_id = chat_id
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if self._task is not None:
            return
        await self.pulse(ChatAction.TYPING)
        self._task = asyncio.create_task(self._keep())

    async def pulse(self, action: ChatAction) -> None:
        try:
            await self._bot.send_chat_action(self._chat_id, action)
        except Exception as exc:
            logger.debug("chat action failed: %s", type(exc).__name__)

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def _keep(self) -> None:
        while True:
            await asyncio.sleep(_ACTION_REFRESH_SECONDS)
            await self.pulse(ChatAction.TYPING)


class TelegramReplyAdmission:
    """Opens a turn she will answer: draft/typing cue first, then vision media.

    Use as an async context manager around ``TurnService.handle`` so the
    typing loop always stops, whether or not the gate opened.
    """

    def __init__(
        self,
        bot: Bot,
        message: Message,
        *,
        media: MessageMedia,
        nearby: RecentMediaCache,
    ) -> None:
        self._bot = bot
        self._message = message
        self._media = media
        self._nearby = nearby
        self._typing = TypingIndicator(bot, message.chat.id)

    async def __aenter__(self) -> TelegramReplyAdmission:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self._typing.stop()

    async def open(self, request: TurnRequest, *, reply_media: bool = True) -> TurnRequest:
        if str(self._message.chat.type) == "private":
            await show_draft(self._bot, self._message.chat.id, self._message.message_id or 1, "")
        await self._typing.start()
        prepared = await self._resolve_media(request.text, reply_media=reply_media)
        if prepared.kind in {"photo", "video", "animation"}:
            await self._typing.pulse(
                ChatAction.UPLOAD_PHOTO if prepared.kind == "photo" else ChatAction.UPLOAD_VIDEO
            )
        return apply_prepared_media(request, prepared)

    async def _resolve_media(self, text: str, *, reply_media: bool) -> PreparedMedia:
        if not reply_media:
            return await self._media.load() if self._media.own else PreparedMedia()
        if self._media.present:
            return await self._media.load()
        # Follow-up «на фото ти» may reply to the bot, not the photo — reuse nearby media.
        # Identity-only «Юко це ти» stays ordinary chat and must not reload the cache.
        if not wants_nearby_media(text):
            return PreparedMedia()
        nearby = self._nearby.get(self._message.chat.id)
        if nearby is None:
            return PreparedMedia()
        prepared = await nearby.load()
        # Oversized or failed nearby media stays out, so the follow-up is not a blind vision turn.
        return prepared if prepared.frames else PreparedMedia()
