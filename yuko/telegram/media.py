"""Prepare photo bytes or video keyframes for a turn. Telegram objects stay here."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from aiogram.types import Message

from yuko.domain.turn import TurnRequest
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
    file_id: str | None = None
    file_size: int | None = None
    duration: int | None = None


class MessageMedia:
    """Visual media on one message (or its reply target), downloaded on first ``load``.

    Building one is free; the Telegram download happens only when a turn
    she answers actually needs the bytes, and only once.
    """

    def __init__(self, bot: FileDownloader, message: Message) -> None:
        self._bot = bot
        self._target = _target(message)
        self._own = self._target is message
        self._loaded: PreparedMedia | None = None

    @property
    def present(self) -> bool:
        return self._target is not None

    @property
    def own(self) -> bool:
        """True when the media is on this message, not on the message it replies to."""
        return self._own

    async def load(self) -> PreparedMedia:
        if self._loaded is None:
            self._loaded = await _prepare_target(self._bot, self._target)
        return self._loaded


class RecentMediaCache:
    """Latest visual media per chat, kept lazy (reply_to miss → still vision)."""

    def __init__(self) -> None:
        self._by_chat: dict[int, MessageMedia] = {}

    def remember(self, chat_id: int, media: MessageMedia) -> None:
        if media.present:
            self._by_chat[chat_id] = media

    def get(self, chat_id: int) -> MessageMedia | None:
        return self._by_chat.get(chat_id)

    def clear(self) -> None:
        self._by_chat.clear()


# Process-local: follow-ups like "на фото ти" after a prior photo turn.
# Identity-only lines such as "Юко це ти" do not reload this cache.
_RECENT_MEDIA = RecentMediaCache()


def recent_media_cache() -> RecentMediaCache:
    return _RECENT_MEDIA


def _is_image_document(source: Any | None) -> bool:
    if source is None:
        return False
    document = getattr(source, "document", None)
    if document is None:
        return False
    mime = document.mime_type or ""
    return mime.startswith("image/")


def _has_visual(source: Any | None) -> bool:
    if source is None:
        return False
    return bool(
        getattr(source, "photo", None)
        or _is_image_document(source)
        or getattr(source, "video", None)
        or getattr(source, "animation", None)
    )


def _target(message: Message) -> Any | None:
    """Prefer media on this message, then reply_to_message, then external_reply."""
    if _has_visual(message):
        return message
    if _has_visual(message.reply_to_message):
        return message.reply_to_message
    external = getattr(message, "external_reply", None)
    if _has_visual(external):
        return external
    return None


async def prepare_media(bot: FileDownloader, message: Message) -> PreparedMedia:
    return await _prepare_target(bot, _target(message))


async def _prepare_target(bot: FileDownloader, target: Any | None) -> PreparedMedia:
    if target is None:
        return PreparedMedia()
    try:
        photo = getattr(target, "photo", None)
        if photo:
            largest = photo[-1]
            if not within_image_limits(getattr(largest, "file_size", None)):
                return PreparedMedia(
                    kind="photo",
                    file_id=largest.file_id,
                    file_size=getattr(largest, "file_size", None),
                )
            data = await download_telegram_file(bot, largest.file_id)
            if not data:
                return PreparedMedia(
                    kind="photo",
                    file_id=largest.file_id,
                    file_size=getattr(largest, "file_size", None),
                )
            return PreparedMedia(
                kind="photo",
                mime="image/jpeg",
                data=data,
                frames=(data,),
                file_id=largest.file_id,
                file_size=getattr(largest, "file_size", None),
            )
        if _is_image_document(target) and getattr(target, "document", None) is not None:
            document = target.document
            if not within_image_limits(document.file_size):
                return PreparedMedia(kind="photo", file_id=document.file_id, file_size=document.file_size)
            data = await download_telegram_file(bot, document.file_id)
            if not data:
                return PreparedMedia(kind="photo", file_id=document.file_id, file_size=document.file_size)
            mime = document.mime_type or mime_for_name(document.file_name)
            return PreparedMedia(
                kind="photo",
                mime=mime,
                data=data,
                frames=(data,),
                file_id=document.file_id,
                file_size=document.file_size,
            )
        clip = getattr(target, "video", None) or getattr(target, "animation", None)
        if clip is None:
            return PreparedMedia()
        kind = "video" if getattr(target, "video", None) else "animation"
        file_id = clip.file_id
        file_size = getattr(clip, "file_size", None)
        duration = getattr(clip, "duration", None)
        if not within_video_limits(file_size, duration):
            return PreparedMedia(kind=kind, file_id=file_id, file_size=file_size, duration=duration)
        frames = await extract_keyframes(bot, file_id, file_size, duration)
        if not frames:
            return PreparedMedia(kind=kind, file_id=file_id, file_size=file_size, duration=duration)
        packed = tuple(frames[:4])
        return PreparedMedia(
            kind=kind,
            mime="image/jpeg",
            data=packed[0],
            frames=packed,
            file_id=file_id,
            file_size=file_size,
            duration=duration,
        )
    except Exception:
        ref = visual_media_ref_from_source(target)
        return PreparedMedia(
            kind="photo" if getattr(target, "photo", None) or _is_image_document(target) else "video",
            file_id=ref[0],
            file_size=ref[1],
            duration=ref[2],
        )


def visual_media_ref(message: Message) -> tuple[str | None, int | None, int | None]:
    """Telegram file id for the same visual target ``MessageMedia`` would load."""
    return visual_media_ref_from_source(_target(message))


def visual_media_ref_from_source(target: Any | None) -> tuple[str | None, int | None, int | None]:
    if target is None:
        return None, None, None
    photo = getattr(target, "photo", None)
    if photo:
        largest = photo[-1]
        return largest.file_id, getattr(largest, "file_size", None), None
    if _is_image_document(target) and getattr(target, "document", None) is not None:
        document = target.document
        return document.file_id, document.file_size, None
    clip = getattr(target, "video", None) or getattr(target, "animation", None)
    if clip is None:
        return None, None, None
    return clip.file_id, getattr(clip, "file_size", None), getattr(clip, "duration", None)


async def reload_retry_media(bot: FileDownloader, request: TurnRequest) -> TurnRequest:
    """Reload a failed turn's photo or clip from the stored Telegram file id."""
    if request.media_bytes or request.media_bytes_list:
        return request
    file_id = request.media_file_id
    if not file_id:
        return request
    kind = request.media_kind
    if kind in {"video", "animation"}:
        if not within_video_limits(request.media_file_size, request.media_duration):
            return request
        frames = await extract_keyframes(
            bot, file_id, request.media_file_size, request.media_duration
        )
        if not frames:
            return request
        packed = tuple(frames[:4])
        return replace(
            request,
            media_bytes=packed[0],
            media_bytes_list=packed,
            media_mime="image/jpeg",
        )
    if not within_image_limits(request.media_file_size):
        return request
    data = await download_telegram_file(bot, file_id)
    if not data:
        return request
    return replace(
        request,
        media_kind=kind or "photo",
        media_bytes=data,
        media_bytes_list=(data,),
        media_mime=request.media_mime or "image/jpeg",
    )
