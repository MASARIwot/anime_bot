"""Every cb: action. Always answer the callback. Personal actions require the owner."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Router
from aiogram.enums import ChatAction
from aiogram.types import CallbackQuery

from yuko.integrations.image_disk_cache import ImageDiskCache
from yuko.repositories.ops import OpsRepository
from yuko.services.callbacks import CallbackService, CatalogBusyRejected
from yuko.services.catalog_browse_busy import CatalogBrowseBusyHold
from yuko.services.reports import ReportService
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.services.turn import TurnService
from yuko.telegram.context import BotIdentity, thread_id_of
from yuko.telegram.media import reload_retry_media
from yuko.telegram.handlers.staff import apply_staff_callback
from yuko.telegram.presenters.callback_delivery import (
    deliver_media,
    deliver_reply,
    edit_or_replace_text,
)
from yuko.telegram.presenters.escaping import prepared_text
from yuko.telegram.presenters.keyboards import force_reply_for, markup_for
from yuko.telegram.presenters.send import send_turn_result, stored_message_id, try_ephemeral

logger = logging.getLogger(__name__)


async def _prefetch_catalog_images(images: ImageDiskCache, urls: tuple[str, ...]) -> None:
    """Best-effort warm of adjacent catalog portraits after the current card lands."""
    for url in urls:
        try:
            await images.fetch(url)
        except Exception:
            logger.info("Catalog image prefetch failed")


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
    image_cache: ImageDiskCache | None = None,
    watch=None,
    polls=None,
    privacy=None,
    turns: TurnService | None = None,
    stickers: StickerCatalog | None = None,
    sticker_cooldown: StickerCooldown | None = None,
    anime=None,
    memory=None,
    tarot_spread=None,
) -> None:
    if query.from_user is None:
        await query.answer()
        return
    chat_id = query.message.chat.id if query.message is not None else None
    thread_id = 0
    message_id = None
    if query.message is not None:
        thread_id = thread_id_of(query.message)
        message_id = query.message.message_id

    catalog_hold: CatalogBrowseBusyHold | None = None
    answered_early = False
    # Snapshot before any await so a tap that started in flight cannot
    # deliver after the first catalog action releases.
    arrival = callbacks.note_callback_arrival(
        chat_id=chat_id,
        thread_id=thread_id,
        message_id=message_id,
    )
    is_staff = reports is not None and await reports.is_report_action(query.data)
    if not is_staff:
        began = await callbacks.begin_catalog_callback(
            query.data,
            chat_id=chat_id,
            thread_id=thread_id,
            message_id=message_id,
            language_code=query.from_user.language_code,
            actor_id=query.from_user.id,
            arrival=arrival,
        )
        if isinstance(began, CatalogBusyRejected):
            try:
                await query.answer(began.toast)
            except Exception:
                logger.info("Catalog busy callback answer failed")
            return
        if isinstance(began, CatalogBrowseBusyHold):
            catalog_hold = began
            # Stop the client spinner before catalog load / Telegram media I/O.
            try:
                await query.answer()
                answered_early = True
            except Exception:
                logger.info("Early catalog callback answer failed")

    try:
        if is_staff:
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
            async def _reload_media(request):
                return await reload_retry_media(bot, request)

            outcome = await callbacks.handle(
                query.data,
                query.from_user.id,
                language_code=query.from_user.language_code,
                chat_id=chat_id,
                thread_id=thread_id,
                message_id=message_id,
                reload_media=_reload_media,
            )
        if not answered_early:
            try:
                await query.answer(outcome.toast or None, show_alert=outcome.alert)
            except Exception:
                logger.info("Callback answer failed")
        elif outcome.toast:
            logger.debug(
                "Catalog toast after early answer discarded (alert=%s): %s",
                outcome.alert,
                outcome.toast[:80],
            )
        if outcome.edit is not None and query.message is not None:
            markup = markup_for(outcome.edit, bot_username=bot_identity.username)
            ephemeral_id = _ephemeral_message_id(query.message)
            edited_id = ephemeral_id if ephemeral_id is not None else query.message.message_id
            if ephemeral_id is not None:
                edited_id = await _edit_ephemeral_screen(
                    bot,
                    query,
                    markup=markup,
                    screen=outcome.edit,
                    ephemeral_id=ephemeral_id,
                )
            else:
                edited_id = await edit_or_replace_text(
                    query.message,
                    screen=outcome.edit,
                    markup=markup,
                    mode=outcome.present,
                    fallback_id=edited_id,
                )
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
        if query.message is not None and (
            outcome.photo_url or outcome.photo_file_id or outcome.post is not None
        ):
            if outcome.photo_url or outcome.photo_file_id:
                try:
                    action_kwargs: dict = {}
                    if thread_id:
                        action_kwargs["message_thread_id"] = thread_id
                    await bot.send_chat_action(
                        query.message.chat.id,
                        ChatAction.UPLOAD_PHOTO,
                        **action_kwargs,
                    )
                except Exception:
                    logger.info("upload_photo chat action failed")
            await deliver_media(
                query.message,
                outcome,
                ops=ops,
                images=image_cache,
            )
        if outcome.reply is not None:
            if query.message is not None:
                await deliver_reply(query.message, outcome.reply)
            elif outcome.reply.settle is not None:
                await outcome.reply.settle(None)
        if (
            outcome.turn is not None
            and query.message is not None
            and turns is not None
            and stickers is not None
            and sticker_cooldown is not None
        ):
            lookup = anime.search if anime is not None else None
            await send_turn_result(
                bot=bot,
                message=query.message,
                result=outcome.turn,
                catalog=stickers,
                cooldown=sticker_cooldown,
                turns=turns,
                poster_lookup=lookup,
                memory=memory,
                privacy=privacy,
                bot_username=bot_identity.username,
                watch=watch,
                polls=polls,
                tarot=tarot_spread,
            )
        if image_cache is not None and outcome.prefetch_urls:
            asyncio.create_task(
                _prefetch_catalog_images(image_cache, outcome.prefetch_urls),
                name="catalog-image-prefetch",
            )
        source_ephemeral = (
            query.message is not None and _ephemeral_message_id(query.message) is not None
        )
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
    finally:
        if catalog_hold is not None:
            catalog_hold.release()


async def _edit_ephemeral_screen(
    bot: Bot,
    query: CallbackQuery,
    *,
    markup,
    screen,
    ephemeral_id: int,
) -> int:
    """Keep a private group watch or /tasks screen visible only to the person."""
    message = query.message
    if message is None or query.from_user is None:
        return ephemeral_id
    body = prepared_text(screen.text, already_html=screen.html)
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
