"""Every cb: action. Always answer the callback. Personal actions require the owner."""

from __future__ import annotations

import logging

from aiogram import Bot, Router
from aiogram.types import CallbackQuery

from yuko.services.callbacks import CallbackService
from yuko.telegram.context import BotIdentity
from yuko.telegram.presenters.keyboards import markup_for
from yuko.telegram.presenters.escaping import prepared_text

logger = logging.getLogger(__name__)

router = Router()


@router.callback_query()
async def handle_callback(
    query: CallbackQuery,
    bot: Bot,
    callbacks: CallbackService,
    bot_identity: BotIdentity,
) -> None:
    if query.from_user is None:
        await query.answer()
        return
    outcome = await callbacks.handle(query.data, query.from_user.id)
    try:
        await query.answer(outcome.toast or None, show_alert=outcome.alert)
    except Exception:
        logger.info("Callback answer failed")
    if outcome.edit is not None and query.message is not None:
        body = prepared_text(outcome.edit.text, already_html=outcome.edit.html)
        markup = markup_for(outcome.edit, bot_username=bot_identity.username)
        try:
            await query.message.edit_text(body, reply_markup=markup)
        except Exception:
            try:
                await query.message.answer(body, reply_markup=markup)
            except Exception:
                logger.warning("Callback edit failed")
    for copy in outcome.copies_to_delete:
        try:
            await bot.delete_message(copy.chat_id, copy.message_id)
        except Exception:
            logger.info("Could not delete a stored Telegram copy")
