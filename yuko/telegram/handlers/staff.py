"""Staff report actions. The callback handler calls this for report buttons."""

from __future__ import annotations

import logging

from aiogram import Bot

from yuko.domain.view import CallbackOutcome
from yuko.services.reports import ReportService

logger = logging.getLogger(__name__)


async def delete_reported_message(bot: Bot, chat_id: int, message_id: int) -> bool:
    try:
        result = await bot.delete_message(chat_id, message_id)
    except Exception as exc:
        logger.info("Could not delete reported message: %s", type(exc).__name__)
        return False
    return bool(result)


async def apply_staff_callback(
    reports: ReportService,
    bot: Bot,
    data: str | None,
    *,
    actor_id: int,
    actor_name: str,
    chat_id: int | None,
    language_code: str | None,
) -> CallbackOutcome:
    async def deleter(target_chat_id: int, message_id: int) -> bool:
        return await delete_reported_message(bot, target_chat_id, message_id)

    return await reports.apply_staff_action(
        data,
        actor_id=actor_id,
        actor_name=actor_name,
        chat_id=chat_id,
        language_code=language_code,
        delete_message=deleter,
    )
