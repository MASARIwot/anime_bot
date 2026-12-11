"""Send operational notices. Failures stay local and do not include secrets."""

from __future__ import annotations

import logging

from aiogram import Bot

from yuko.services.ops import OpsNotice

logger = logging.getLogger(__name__)


async def send_notice(bot: Bot, notice: OpsNotice | None) -> None:
    if notice is None:
        return
    try:
        await bot.send_message(notice.chat_id, notice.text)
    except Exception as exc:
        logger.info("Operational notice send failed: %s", type(exc).__name__)


async def send_notices(bot: Bot, notices: list[OpsNotice | None]) -> None:
    for notice in notices:
        await send_notice(bot, notice)
