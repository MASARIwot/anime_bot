"""Mark a chat left when Telegram says the bot is gone."""

from __future__ import annotations

import logging
from typing import Any

from aiogram import Bot
from aiogram.client.session.middlewares.base import BaseRequestMiddleware, NextRequestMiddlewareType
from aiogram.exceptions import TelegramRetryAfter
from aiogram.methods.base import TelegramType

from yuko.services.ops import OpsService
from yuko.telegram.notices import send_notice

logger = logging.getLogger(__name__)


class DepartureMiddleware(BaseRequestMiddleware):
    def __init__(self, ops: OpsService) -> None:
        self._ops = ops
        self._busy = False

    async def __call__(
        self,
        make_request: NextRequestMiddlewareType[TelegramType],
        bot: Bot,
        method: Any,
    ) -> Any:
        try:
            return await make_request(bot, method)
        except TelegramRetryAfter:
            # Flood control is transient; RetryAfterMiddleware owns the wait/retry.
            raise
        except Exception as exc:
            chat_id = getattr(method, "chat_id", None)
            if self._busy or not isinstance(chat_id, int):
                raise
            self._busy = True
            try:
                notice = await self._ops.note_send_failure(chat_id, str(exc))
                await send_notice(bot, notice)
            except Exception:
                logger.info("Departure check failed for chat %s", chat_id)
            finally:
                self._busy = False
            raise
