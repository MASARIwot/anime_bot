"""Deliver callback screens/media: edit when possible, else replace or stack.

Handlers orchestrate toasts and side effects; this module owns Telegram
editMessage* / sendPhoto / sendMessage choices for CallbackOutcome payloads.
"""

from __future__ import annotations

import logging

from aiogram.enums import ParseMode
from aiogram.types import InputMediaPhoto

from yuko.domain.view import CallbackOutcome, PresentMode, Screen
from yuko.repositories.ops import OpsRepository
from yuko.telegram.presenters.escaping import prepared_text
from yuko.telegram.presenters.keyboards import markup_for
from yuko.telegram.presenters.rich import rich_message_for

logger = logging.getLogger(__name__)


def _message_not_modified(exc: BaseException) -> bool:
    return "message is not modified" in str(exc).lower()


def _has_photo(message) -> bool:
    return bool(getattr(message, "photo", None))


def _is_media_message(message) -> bool:
    return _has_photo(message) or bool(getattr(message, "animation", None))


async def best_effort_delete(message) -> None:
    try:
        await message.delete()
    except Exception:
        logger.info("Could not delete prior callback message before replace")


async def edit_or_replace_text(
    message,
    *,
    screen: Screen,
    markup,
    mode: PresentMode,
    fallback_id: int,
) -> int:
    """editMessageText on text messages; media→text uses REPLACE delete+send."""
    body = prepared_text(screen.text, already_html=screen.html)
    if not _is_media_message(message):
        try:
            if screen.rich is not None:
                edited = await message.edit_text(
                    body,
                    reply_markup=markup,
                    rich_message=rich_message_for(screen.rich),
                )
            else:
                edited = await message.edit_text(body, reply_markup=markup)
            if edited is not None and getattr(edited, "message_id", None):
                return int(edited.message_id)
            return fallback_id
        except Exception as exc:
            if _message_not_modified(exc):
                return fallback_id
            try:
                await message.edit_reply_markup(reply_markup=markup)
                return fallback_id
            except Exception:
                pass
    # Photo/animation → text: Telegram rejects editMessageText.
    if mode is PresentMode.REPLACE:
        await best_effort_delete(message)
    try:
        answered = await message.answer(body, reply_markup=markup)
        if answered is not None:
            return int(answered.message_id)
    except Exception:
        logger.warning("Callback text deliver failed")
    return fallback_id


async def try_edit_photo(message, photo, caption: str, markup) -> bool:
    """editMessageMedia for photo→photo. Text→photo returns False."""
    if not _has_photo(message):
        return False
    try:
        media = InputMediaPhoto(
            media=photo,
            caption=caption,
            parse_mode=ParseMode.HTML,
        )
        await message.edit_media(media=media, reply_markup=markup)
        return True
    except Exception as exc:
        if _message_not_modified(exc):
            return True
        logger.info("In-place photo edit failed; will send a new message")
        return False


async def _send_follow_up(message, text: str | None, **kwargs) -> None:
    if not text:
        return
    try:
        await message.answer(text, **kwargs)
    except Exception:
        logger.warning("Callback follow-up send failed")


async def deliver_media(
    message,
    outcome: CallbackOutcome,
    *,
    ops: OpsRepository | None = None,
    thread_id: int | None = None,
) -> None:
    """Photo (and optional post keyboard) for a callback: REPLACE or STACK."""
    kwargs: dict = {}
    if thread_id:
        kwargs["message_thread_id"] = thread_id
    markup = None
    if outcome.post is not None:
        markup = markup_for(outcome.post, bot_username="")
    photo = outcome.photo_file_id or outcome.photo_url
    if photo is None:
        if outcome.post is not None:
            from yuko.telegram.presenters.send import send_screen

            try:
                await send_screen(message, outcome.post)
            except Exception:
                logger.warning("Callback post failed")
            await _send_follow_up(message, outcome.follow_up, **kwargs)
        return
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
    replace = outcome.present is PresentMode.REPLACE
    if replace and await try_edit_photo(message, photo, caption, markup):
        await _send_follow_up(message, outcome.follow_up, **kwargs)
        return
    if replace:
        await best_effort_delete(message)
    try:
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
            await message.answer(
                caption or "",
                reply_markup=markup,
                parse_mode=ParseMode.HTML,
                **kwargs,
            )
        except Exception:
            logger.warning("Catalog/anime detail send failed")
    await _send_follow_up(message, outcome.follow_up, **kwargs)
