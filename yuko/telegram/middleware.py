"""Upsert chat, user, and membership, and expose the thread id."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import Message, TelegramObject

from yuko.repositories.chats import ChatRepository
from yuko.repositories.users import UserRepository
from yuko.services.ops import OpsService
from yuko.telegram.context import thread_id_of
from yuko.telegram.notices import send_notice

_CHAT_TYPES = {"private", "group", "supergroup"}


class IdentityMiddleware(BaseMiddleware):
    def __init__(
        self,
        chats: ChatRepository,
        users: UserRepository,
        ops: OpsService | None = None,
    ) -> None:
        self._chats = chats
        self._users = users
        self._ops = ops

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        message = event if isinstance(event, Message) else None
        if message is not None and message.from_user is not None and str(message.chat.type) in _CHAT_TYPES:
            if message.migrate_from_chat_id:
                await self._chats.rewrite_chat_id(int(message.migrate_from_chat_id), message.chat.id)
            if message.migrate_to_chat_id:
                await self._chats.rewrite_chat_id(message.chat.id, int(message.migrate_to_chat_id))
            known = await self._chats.get(message.chat.id)
            # Unknown chats are bootstrapped below. Only page ops when a chat we
            # marked left/kicked starts receiving messages again without a join event.
            if (
                known is not None
                and known.status in {"left", "kicked"}
                and self._ops is not None
            ):
                notice = await self._ops.detected(
                    chat_id=message.chat.id,
                    title=message.chat.title,
                    chat_type=str(message.chat.type),
                    message_id=message.message_id,
                    prior_status=known.status,
                )
                bot = data.get("bot")
                if bot is not None:
                    await send_notice(bot, notice)
            await self._users.upsert(
                user_id=message.from_user.id,
                username=message.from_user.username,
                first_name=message.from_user.first_name,
                language_code=message.from_user.language_code,
            )
            await self._chats.upsert(
                chat_id=message.chat.id,
                chat_type=str(message.chat.type),
                title=message.chat.title,
                is_forum=bool(getattr(message.chat, "is_forum", False)),
            )
            await self._chats.touch_member(message.chat.id, message.from_user.id)
            data["thread_id"] = thread_id_of(message)
        return await handler(event, data)
