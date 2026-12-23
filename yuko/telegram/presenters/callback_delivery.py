"""Deliver callback screens/media: edit when possible, else replace or stack.

Handlers orchestrate toasts and side effects; this module owns Telegram
editMessage* / sendPhoto / sendMessage choices for CallbackOutcome payloads.

Media preference (Telegram best practice): reuse ``file_id`` from ops when
cached → else URL → on URL failure, upload bytes from an injected
``ImageDiskCache`` and store the new ``file_id``.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Protocol

from aiogram.enums import ParseMode
from aiogram.types import BufferedInputFile, FSInputFile, InputMediaPhoto

from yuko.domain.view import CallbackOutcome, CallbackReply, PresentMode, Screen
from yuko.repositories.ops import OpsRepository
from yuko.telegram.presenters.escaping import prepared_text
from yuko.telegram.presenters.keyboards import markup_for
from yuko.telegram.presenters.rich import rich_message_for
from yuko.telegram.presenters.text_layout import TEXT_LAYOUT

logger = logging.getLogger(__name__)


class ImageBytesSource(Protocol):
    def get(self, url: str) -> bytes | None: ...

    async def fetch(self, url: str) -> bytes | None: ...


def _message_not_modified(exc: BaseException) -> bool:
    return "message is not modified" in str(exc).lower()


def _has_photo(message) -> bool:
    return bool(getattr(message, "photo", None))


def _is_media_message(message) -> bool:
    return _has_photo(message) or bool(getattr(message, "animation", None))


def _photo_file_id(message) -> str | None:
    photos = getattr(message, "photo", None) or ()
    if not photos:
        return None
    largest = photos[-1]
    file_id = getattr(largest, "file_id", None)
    return str(file_id) if file_id else None


async def _remember_file_id(
    ops: OpsRepository | None,
    cache_key: str | None,
    message,
) -> None:
    if ops is None or not cache_key:
        return
    file_id = _photo_file_id(message)
    if not file_id:
        return
    try:
        await ops.put_media(cache_key, file_id)
    except Exception:
        logger.info("Could not persist media file_id for %s", cache_key)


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
    edited = await try_edit_photo_result(message, photo, caption, markup)
    return edited is not None


async def try_edit_photo_result(message, photo, caption: str, markup):
    """Like ``try_edit_photo``, but returns the edited message (or original) on success."""
    if not _has_photo(message):
        return None
    try:
        media = InputMediaPhoto(
            media=photo,
            caption=caption,
            parse_mode=ParseMode.HTML,
        )
        edited = await message.edit_media(media=media, reply_markup=markup)
        return edited if edited is not None else message
    except Exception as exc:
        if _message_not_modified(exc):
            return message
        logger.info("In-place photo edit failed; will send a new message")
        return None


async def deliver_reply(message, reply: CallbackReply) -> None:
    """Send ``reply`` as a reply to the tapped message, then settle it with the outcome."""
    sent_id: int | None = None
    try:
        sent = await message.reply(
            prepared_text(reply.text, already_html=reply.html),
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
        if sent is not None and getattr(sent, "message_id", None):
            sent_id = int(sent.message_id)
    except Exception:
        logger.warning("Callback reply send failed")
    finally:
        if reply.settle is not None:
            await reply.settle(sent_id)


async def _send_follow_up(message, text: str | None, **kwargs) -> None:
    if not text:
        return
    try:
        await message.answer(text, **kwargs)
    except Exception:
        logger.warning("Callback follow-up send failed")


def _buffered_from_bytes(data: bytes, *, cache_key: str | None) -> BufferedInputFile:
    name = cache_key or "catalog.jpg"
    safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in name)[:80]
    return BufferedInputFile(data, filename=f"{safe or 'catalog'}.jpg")


async def _resolve_photo(
    outcome: CallbackOutcome,
    *,
    ops: OpsRepository | None,
    images: ImageBytesSource | None,
):
    """Prefer Telegram file_id, else cached bytes, else URL for Telegram to fetch."""
    if outcome.photo_file_id:
        return outcome.photo_file_id
    if outcome.cache_key and ops is not None:
        try:
            cached = await ops.get_media(outcome.cache_key)
        except Exception:
            cached = None
        if cached is not None and cached.file_id:
            return cached.file_id
    if outcome.photo_path and Path(outcome.photo_path).is_file():
        return FSInputFile(outcome.photo_path)
    if outcome.photo_url and images is not None:
        # Warm disk hit: upload bytes ourselves (stable) instead of a CDN URL.
        local = images.get(outcome.photo_url)
        if local:
            return _buffered_from_bytes(local, cache_key=outcome.cache_key)
    return outcome.photo_url


async def _bytes_input(url: str, images: ImageBytesSource, *, cache_key: str | None):
    data = await images.fetch(url)
    if not data:
        return None
    return _buffered_from_bytes(data, cache_key=cache_key)


async def deliver_media(
    message,
    outcome: CallbackOutcome,
    *,
    ops: OpsRepository | None = None,
    thread_id: int | None = None,
    images: ImageBytesSource | None = None,
) -> None:
    """Photo (and optional post keyboard) for a callback: REPLACE or STACK."""
    kwargs: dict = {}
    if thread_id:
        kwargs["message_thread_id"] = thread_id
    markup = None
    if outcome.post is not None:
        markup = markup_for(outcome.post, bot_username="")
    photo = await _resolve_photo(outcome, ops=ops, images=images)
    if photo is None:
        if outcome.edit_only:
            logger.warning("Tarot pager photo is missing; leaving the spread message in place")
            return
        if outcome.post is not None:
            from yuko.telegram.presenters.send import send_screen

            try:
                await send_screen(message, outcome.post)
            except Exception:
                logger.warning("Callback post failed")
            await _send_follow_up(message, outcome.follow_up, **kwargs)
        return
    caption = TEXT_LAYOUT.caption(outcome.photo_caption or "", html=True)
    # Rich text detail without attaching the same keyboard twice on the photo.
    if outcome.post is not None and outcome.post.rich is not None and markup is None:
        from yuko.telegram.presenters.send import send_screen

        try:
            await send_screen(message, outcome.post)
        except Exception:
            logger.info("Rich anime detail fell back to the poster caption")
    replace = outcome.present is PresentMode.REPLACE
    if replace:
        edited = await try_edit_photo_result(message, photo, caption, markup)
        if edited is not None:
            await _remember_file_id(ops, outcome.cache_key, edited)
            await _send_follow_up(message, outcome.follow_up, **kwargs)
            return
        if outcome.edit_only:
            logger.warning("Tarot pager edit failed; leaving the spread message in place")
            return
        await best_effort_delete(message)
    sent = await _answer_photo_with_fallback(
        message,
        photo,
        caption=caption,
        markup=markup,
        outcome=outcome,
        images=images,
        **kwargs,
    )
    if sent is not None:
        await _remember_file_id(ops, outcome.cache_key, sent)
    await _send_follow_up(message, outcome.follow_up, **kwargs)


async def _answer_photo_with_fallback(
    message,
    photo,
    *,
    caption: str,
    markup,
    outcome: CallbackOutcome,
    images: ImageBytesSource | None,
    **kwargs,
):
    try:
        return await message.answer_photo(
            photo,
            caption=caption,
            reply_markup=markup,
            parse_mode=ParseMode.HTML,
            **kwargs,
        )
    except Exception:
        logger.warning("Catalog/anime poster send failed")
    # URL/file_id rejected — download via size-capped cache and upload bytes.
    url = outcome.photo_url
    if url and images is not None and not isinstance(photo, BufferedInputFile):
        buffered = await _bytes_input(url, images, cache_key=outcome.cache_key)
        if buffered is not None:
            try:
                return await message.answer_photo(
                    buffered,
                    caption=caption,
                    reply_markup=markup,
                    parse_mode=ParseMode.HTML,
                    **kwargs,
                )
            except Exception:
                logger.warning("Catalog/anime poster upload-from-cache failed")
    try:
        await message.answer(
            caption or "",
            reply_markup=markup,
            parse_mode=ParseMode.HTML,
            **kwargs,
        )
    except Exception:
        logger.warning("Catalog/anime detail send failed")
    return None
