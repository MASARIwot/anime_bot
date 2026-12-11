"""Prepare photo bytes or video keyframes for a turn. Telegram objects stay here."""

from __future__ import annotations

from dataclasses import dataclass

from aiogram.types import Message

from yuko.integrations.media import (
    FileDownloader,
    download_telegram_file,
    extract_keyframes,
    mime_for_name,
    within_image_limits,
    within_video_limits,
)


@dataclass(frozen=True, slots=True)
class PreparedMedia:
    kind: str | None = None
    mime: str | None = None
    data: bytes | None = None
    frames: tuple[bytes, ...] = ()


def _is_image_document(message: Message | None) -> bool:
    if message is None or message.document is None:
        return False
    mime = message.document.mime_type or ""
    return mime.startswith("image/")


def _has_visual(message: Message | None) -> bool:
    if message is None:
        return False
    return bool(message.photo or _is_image_document(message) or message.video or message.animation)


def _target(message: Message) -> Message | None:
    if _has_visual(message):
        return message
    if _has_visual(message.reply_to_message):
        return message.reply_to_message
    return None


async def prepare_media(bot: FileDownloader, message: Message) -> PreparedMedia:
    target = _target(message)
    if target is None:
        return PreparedMedia()
    try:
        if target.photo:
            photo = target.photo[-1]
            if not within_image_limits(getattr(photo, "file_size", None)):
                return PreparedMedia(kind="photo")
            data = await download_telegram_file(bot, photo.file_id)
            if not data:
                return PreparedMedia(kind="photo")
            return PreparedMedia(kind="photo", mime="image/jpeg", data=data, frames=(data,))
        if _is_image_document(target) and target.document is not None:
            if not within_image_limits(target.document.file_size):
                return PreparedMedia(kind="photo")
            data = await download_telegram_file(bot, target.document.file_id)
            if not data:
                return PreparedMedia(kind="photo")
            mime = target.document.mime_type or mime_for_name(target.document.file_name)
            return PreparedMedia(kind="photo", mime=mime, data=data, frames=(data,))
        clip = target.video or target.animation
        if clip is None:
            return PreparedMedia()
        kind = "video" if target.video else "animation"
        if not within_video_limits(getattr(clip, "file_size", None), getattr(clip, "duration", None)):
            return PreparedMedia(kind=kind)
        frames = await extract_keyframes(
            bot,
            clip.file_id,
            getattr(clip, "file_size", None),
            getattr(clip, "duration", None),
        )
        if not frames:
            return PreparedMedia(kind=kind)
        packed = tuple(frames[:4])
        return PreparedMedia(kind=kind, mime="image/jpeg", data=packed[0], frames=packed)
    except Exception:
        return PreparedMedia(kind="photo" if target.photo or _is_image_document(target) else "video")
