"""Session middleware: honour Telegram 429 ``retry_after`` with capped retries.

Telegram FAQ: wait the stated delay, then repeat the same method. Without this,
a café burst (photos + edits + chat actions) can drop a send once flood control
trips. Registered on ``bot.session`` next to ``DepartureMiddleware``.
"""

from __future__ import annotations

import asyncio
import logging

from typing import Any

from aiogram import Bot
from aiogram.client.session.middlewares.base import BaseRequestMiddleware, NextRequestMiddlewareType
from aiogram.exceptions import TelegramRetryAfter
from aiogram.methods.base import TelegramType

logger = logging.getLogger(__name__)

DEFAULT_MAX_RETRIES = 3
# Cap a single sleep so a wild retry_after cannot stall the process for minutes.
DEFAULT_MAX_SLEEP_SECONDS = 60.0


class RetryAfterMiddleware(BaseRequestMiddleware):
    """Sleep ``retry_after`` (capped) and re-issue the same Telegram method."""

    def __init__(
        self,
        *,
        max_retries: int = DEFAULT_MAX_RETRIES,
        max_sleep_seconds: float = DEFAULT_MAX_SLEEP_SECONDS,
    ) -> None:
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        if max_sleep_seconds <= 0:
            raise ValueError("max_sleep_seconds must be positive")
        self._max_retries = max_retries
        self._max_sleep = max_sleep_seconds

    async def __call__(
        self,
        make_request: NextRequestMiddlewareType[TelegramType],
        bot: Bot,
        method: Any,
    ) -> Any:
        attempt = 0
        while True:
            try:
                return await make_request(bot, method)
            except TelegramRetryAfter as exc:
                if attempt >= self._max_retries:
                    raise
                delay = float(exc.retry_after)
                if delay < 0:
                    delay = 0.0
                delay = min(delay, self._max_sleep)
                attempt += 1
                logger.warning(
                    "Telegram flood control on %s; retry %s/%s after %.1fs",
                    type(method).__name__,
                    attempt,
                    self._max_retries,
                    delay,
                )
                await asyncio.sleep(delay)
