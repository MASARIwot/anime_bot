"""Every cb: action. Always answer the callback. Personal actions require the owner."""

from __future__ import annotations

import logging

from aiogram import Bot, Router
from aiogram.types import CallbackQuery

from yuko.repositories.ops import OpsRepository
from yuko.services.callbacks import CallbackService
from yuko.services.reports import ReportService
from yuko.telegram.context import BotIdentity, thread_id_of
from yuko.telegram.handlers.staff import apply_staff_callback
from yuko.telegram.presenters.escaping import prepared_text
from yuko.telegram.presenters.keyboards import force_reply_for, markup_for
from yuko.telegram.presenters.send import stored_message_id, try_ephemeral

logger = logging.getLogger(__name__)


def _ephemeral_message_id(message) -> int | None:
    value = getattr(message, "ephemeral_message_id", None)
    if value is None:
        return None
    return int(value)

router = Router()


@router.callback_query()
async def handle_callback(
    query: CallbackQuery,
    bot: Bot,
    callbacks: CallbackService,
    bot_identity: BotIdentity,
    ops: OpsRepository | None = None,
    reports: ReportService | None = None,
    watch=None,
    polls=None,
    privacy=None,
) -> None:
    if query.from_user is None:
        await query.answer()
        return
    chat_id = query.message.chat.id if query.message is not None else None
    thread_id = 0
    if query.message is not None:
        thread_id = thread_id_of(query.message)
    if reports is not None and await reports.is_report_action(query.data):
        outcome = await apply_staff_callback(
            reports,
            bot,
            query.data,
            actor_id=query.from_user.id,
            actor_name=query.from_user.first_name or str(query.from_user.id),
            chat_id=chat_id,
            language_code=query.from_user.language_code,
        )
    else:
        outcome = await callbacks.handle(
            query.data,
            query.from_user.id,
            language_code=query.from_user.language_code,
            chat_id=chat_id,
            thread_id=thread_id,
        )
    try:
        await query.answer(outcome.toast or None, show_alert=outcome.alert)
    except Exception:
        logger.info("Callback answer failed")
    if outcome.edit is not None and query.message is not None:
        body = prepared_text(outcome.edit.text, already_html=outcome.edit.html)
        markup = markup_for(outcome.edit, bot_username=bot_identity.username)
        ephemeral_id = _ephemeral_message_id(query.message)
        edited_id = ephemeral_id if ephemeral_id is not None else query.message.message_id
        if ephemeral_id is not None:
            edited_id = await _edit_ephemeral_screen(
                bot,
                query,
                body=body,
                markup=markup,
                screen=outcome.edit,
                ephemeral_id=ephemeral_id,
            )
        else:
            try:
                if outcome.edit.rich is not None:
                    from yuko.telegram.presenters.rich import rich_message_for

                    edited = await query.message.edit_text(
                        body, reply_markup=markup, rich_message=rich_message_for(outcome.edit.rich)
                    )
                else:
                    edited = await query.message.edit_text(body, reply_markup=markup)
                if edited is not None and getattr(edited, "message_id", None):
                    edited_id = edited.message_id
            except Exception:
                try:
                    answered = await query.message.answer(body, reply_markup=markup)
                    if answered is not None:
                        edited_id = answered.message_id
                except Exception:
                    logger.warning("Callback edit failed")
        reply_message_id = None
        if outcome.prompt is not None:
            try:
                if ephemeral_id is not None:
                    prompted = await try_ephemeral(
                        bot,
                        chat_id=query.message.chat.id,
                        user_id=query.from_user.id,
                        text=prepared_text(outcome.prompt.text, already_html=outcome.prompt.html),
                        markup=force_reply_for(outcome.prompt),
                        thread_id=thread_id or None,
                    )
                    if prompted is not None:
                        reply_message_id = stored_message_id(prompted)
                else:
                    prompted = await query.message.answer(
                        prepared_text(outcome.prompt.text, already_html=outcome.prompt.html),
                        reply_markup=force_reply_for(outcome.prompt),
                    )
                    reply_message_id = prompted.message_id
            except Exception:
                logger.info("Watch force reply failed")
        if watch is not None and (outcome.prompt_ids or outcome.reply_prompt_id):
            await watch.bind_prompts(
                outcome.prompt_ids,
                edited_id,
                outcome.reply_prompt_id,
                reply_message_id,
            )
        if polls is not None and (outcome.prompt_ids or outcome.reply_prompt_id):
            await polls.bind_prompts(
                outcome.prompt_ids,
                edited_id,
                outcome.reply_prompt_id,
                reply_message_id,
            )
    if outcome.notice_chat_id is not None and outcome.notice_text:
        kwargs: dict = {}
        if outcome.notice_thread_id:
            kwargs["message_thread_id"] = outcome.notice_thread_id
        try:
            await bot.send_message(
                outcome.notice_chat_id,
                prepared_text(outcome.notice_text, already_html=False),
                **kwargs,
            )
        except Exception:
            logger.info("Watch saved notice failed")
    if query.message is not None and (outcome.photo_url or outcome.photo_file_id or outcome.post is not None):
        await _post_detail(query, bot, outcome, ops)
    source_ephemeral = query.message is not None and _ephemeral_message_id(query.message) is not None
    for copy in outcome.copies_to_delete:
        try:
            if source_ephemeral:
                await bot.delete_ephemeral_message(
                    copy.chat_id, query.from_user.id, copy.message_id
                )
            else:
                await bot.delete_message(copy.chat_id, copy.message_id)
        except Exception:
            logger.info("Could not delete a stored Telegram copy")


async def _edit_ephemeral_screen(
    bot: Bot,
    query: CallbackQuery,
    *,
    body: str,
    markup,
    screen,
    ephemeral_id: int,
) -> int:
    """Keep a private group watch or /tasks screen visible only to the person."""
    message = query.message
    if message is None or query.from_user is None:
        return ephemeral_id
    kwargs: dict = {}
    if screen.rich is not None:
        from yuko.telegram.presenters.rich import rich_message_for

        kwargs["rich_message"] = rich_message_for(screen.rich)
    try:
        await bot.edit_ephemeral_message_text(
            chat_id=message.chat.id,
            receiver_user_id=query.from_user.id,
            ephemeral_message_id=ephemeral_id,
            text=body,
            reply_markup=markup,
            **kwargs,
        )
        return ephemeral_id
    except Exception:
        logger.info("Ephemeral callback edit failed")
    sent = await try_ephemeral(
        bot,
        chat_id=message.chat.id,
        user_id=query.from_user.id,
        text=body,
        markup=markup,
        thread_id=thread_id_of(message) or None,
        document=screen.rich,
    )
    if sent is not None:
        return stored_message_id(sent)
    return ephemeral_id


async def _post_detail(query: CallbackQuery, bot: Bot, outcome, ops: OpsRepository | None) -> None:
    message = query.message
    if message is None:
        return
    thread_id = thread_id_of(message) or None
    kwargs: dict = {}
    if thread_id:
        kwargs["message_thread_id"] = thread_id
    markup = None
    if outcome.post is not None:
        from yuko.telegram.context import BotIdentity

        identity = BotIdentity(id=0, username="")
        # Bot username only needed for deep links; browse cards use callbacks.
        markup = markup_for(outcome.post, bot_username=identity.username)
    if outcome.photo_url or outcome.photo_file_id:
        photo = outcome.photo_file_id or outcome.photo_url
        if outcome.photo_file_id is None and outcome.cache_key and ops is not None:
            cached = await ops.get_media(outcome.cache_key)
            if cached is not None:
                photo = cached.file_id
        caption = (outcome.photo_caption or "")[:1024]
        # Rich text detail without attaching the same keyboard twice on the photo.
        if outcome.post is not None and outcome.post.rich is not None and markup is None:
            from yuko.telegram.presenters.send import send_screen

            try:
                await send_screen(message, outcome.post)
            except Exception:
                logger.info("Rich anime detail fell back to the poster caption")
        try:
            from aiogram.enums import ParseMode

            sent = await message.answer_photo(
                photo,
                caption=caption,
                reply_markup=markup,
                parse_mode=ParseMode.HTML,
                **kwargs,
            )
            if (
                ops is not None
                and outcome.cache_key
                and sent is not None
                and getattr(sent, "photo", None)
            ):
                await ops.put_media(outcome.cache_key, sent.photo[-1].file_id)
        except Exception:
            logger.warning("Catalog/anime poster send failed")
            try:
                from aiogram.enums import ParseMode

                await message.answer(
                    caption or "",
                    reply_markup=markup,
                    parse_mode=ParseMode.HTML,
                    **kwargs,
                )
            except Exception:
                logger.warning("Catalog/anime detail send failed")
        if outcome.follow_up:
            try:
                await message.answer(outcome.follow_up, **kwargs)
            except Exception:
                logger.warning("Anime detail overflow send failed")
        return
    if outcome.post is not None:
        from yuko.telegram.presenters.send import send_screen

        try:
            await send_screen(message, outcome.post)
        except Exception:
            logger.warning("Callback post failed")
        if outcome.follow_up:
            try:
                await message.answer(outcome.follow_up, **kwargs)
            except Exception:
                logger.warning("Callback follow-up failed")
