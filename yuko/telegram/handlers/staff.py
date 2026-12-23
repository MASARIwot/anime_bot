"""Staff report actions. The callback handler calls this for report buttons."""

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.types import Message

from yuko.domain.view import CallbackOutcome
from yuko.services.reports import ReportCase, ReportService
from yuko.telegram.context import BotIdentity
from yuko.telegram.presenters.escaping import prepared_text
from yuko.telegram.presenters.keyboards import markup_for

logger = logging.getLogger(__name__)


async def delete_reported_message(bot: Bot, chat_id: int, message_id: int) -> bool:
    try:
        result = await bot.delete_message(chat_id, message_id)
    except Exception as exc:
        logger.info("Could not delete reported message: %s", type(exc).__name__)
        return False
    return bool(result)


async def ban_chat_user(bot: Bot, chat_id: int, user_id: int) -> bool:
    try:
        result = await bot.ban_chat_member(chat_id, user_id)
    except Exception as exc:
        logger.info("Could not ban chat member: %s", type(exc).__name__)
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

    async def banner(target_chat_id: int, user_id: int) -> bool:
        return await ban_chat_user(bot, target_chat_id, user_id)

    return await reports.apply_staff_action(
        data,
        actor_id=actor_id,
        actor_name=actor_name,
        chat_id=chat_id,
        language_code=language_code,
        delete_message=deleter,
        ban_user=banner,
    )


async def post_staff_case(
    *,
    bot: Bot,
    reports: ReportService,
    case: ReportCase,
    source: Message,
    bot_identity: BotIdentity,
) -> bool:
    """Post a case to MODERATION_CHAT_ID with optional forward.

    True once staff hold the case card. A failed forward or bookkeeping step after
    that is logged but does not undo delivery.
    """
    if case.staff_text is None or case.moderation_chat_id is None or case.report_id is None:
        return False
    try:
        markup = markup_for(case.screen, bot_username=bot_identity.username) if case.screen else None
        posted = await bot.send_message(
            case.moderation_chat_id,
            prepared_text(case.staff_text, already_html=True),
            reply_markup=markup,
        )
    except Exception as exc:
        logger.warning(
            "Staff case %s did not reach moderation chat %s: %s",
            case.report_id,
            case.moderation_chat_id,
            type(exc).__name__,
        )
        return False
    owner = case.reported_user_id or (source.from_user.id if source.from_user else 0)
    try:
        await reports.remember_posted(
            report_id=case.report_id,
            chat_id=case.moderation_chat_id,
            message_id=posted.message_id,
            user_id=owner,
        )
        if case.forward and case.forward_message_id is not None:
            forwarded = await bot.forward_message(
                case.moderation_chat_id, source.chat.id, case.forward_message_id
            )
            await reports.remember_forward(
                chat_id=case.moderation_chat_id,
                message_id=forwarded.message_id,
                user_id=owner,
            )
    except Exception as exc:
        logger.warning(
            "Staff case %s posted; forward or bookkeeping failed: %s",
            case.report_id,
            type(exc).__name__,
        )
    return True
