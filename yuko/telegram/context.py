"""Build a TurnRequest from a Telegram message. Telegram objects stay here."""

from __future__ import annotations

from dataclasses import dataclass

from aiogram.types import Message

from dataclasses import replace

from yuko.domain.turn import Mention, TurnRequest
from yuko.telegram.media import PreparedMedia, visual_media_ref


@dataclass(frozen=True, slots=True)
class BotIdentity:
    id: int
    username: str


def _media_marker_from_source(source: object) -> tuple[str, str | None]:
    if getattr(source, "photo", None):
        return "[photo]", "photo"
    if getattr(source, "video", None):
        return "[video]", "video"
    if getattr(source, "animation", None):
        return "[animation]", "animation"
    document = getattr(source, "document", None)
    if document is not None:
        mime = getattr(document, "mime_type", None) or ""
        if str(mime).startswith("image/"):
            return "[photo]", "photo"
        return "[document]", "document"
    if getattr(source, "audio", None):
        return "[audio]", "audio"
    if getattr(source, "voice", None):
        return "[voice message]", "voice"
    if getattr(source, "sticker", None):
        return "[sticker]", "sticker"
    return "", None


def _media_marker(message: Message) -> tuple[str, str | None]:
    return _media_marker_from_source(message)


def _forward_label(message: Message) -> str:
    origin = getattr(message, "forward_origin", None)
    if origin is None:
        return ""
    if getattr(origin, "sender_user", None):
        src = origin.sender_user.first_name or "user"
        return f"Forwarded from {src}"
    if getattr(origin, "sender_user_name", None):
        return f"Forwarded from {origin.sender_user_name}"
    if getattr(origin, "chat", None):
        src = origin.chat.title or origin.chat.username or "chat"
        return f"Forwarded from {src}"
    if getattr(origin, "author_signature", None):
        return f"Forwarded from {origin.author_signature}"
    return "Forwarded"


def _mentions(message: Message) -> tuple[Mention, ...]:
    found: list[Mention] = []
    entities = list(message.entities or []) + list(message.caption_entities or [])
    source = message.text or message.caption or ""
    for entity in entities:
        if entity.type == "mention":
            raw = source[entity.offset : entity.offset + entity.length]
            found.append(Mention(username=raw.lstrip("@")))
        elif entity.type == "text_mention" and entity.user is not None:
            found.append(Mention(username=entity.user.username, user_id=entity.user.id))
    return tuple(found)


def thread_id_of(message: Message) -> int:
    if getattr(message, "is_topic_message", False) and message.message_thread_id:
        return int(message.message_thread_id)
    if message.message_thread_id and getattr(message.chat, "is_forum", False):
        return int(message.message_thread_id)
    return 0


def message_text(message: Message) -> str:
    return (message.text or message.caption or "").strip()


def _reply_excerpt(message: Message) -> str:
    """Caption/text of the replied-to message, with a media marker when present."""
    reply = message.reply_to_message
    if reply is None:
        external = getattr(message, "external_reply", None)
        if external is None:
            return ""
        # External replies carry media but not caption text; marker is still useful.
        marker, _kind = _media_marker_from_source(external)
        return marker
    text = (reply.text or reply.caption or "").strip()
    marker, _kind = _media_marker(reply)
    if marker and text:
        return f"{marker} {text}"
    return marker or text


def turn_request_from_message(
    message: Message,
    *,
    bot: BotIdentity,
    media_bytes: bytes | None = None,
    media_mime: str | None = None,
) -> TurnRequest:
    marker, kind = _media_marker(message)
    file_id, file_size, duration = visual_media_ref(message)
    user = message.from_user
    reply = message.reply_to_message
    reply_text = _reply_excerpt(message)
    reply_user = reply.from_user if reply is not None else None
    return TurnRequest(
        chat_id=message.chat.id,
        user_id=user.id if user else 0,
        chat_type=str(message.chat.type),
        thread_id=thread_id_of(message),
        text=message_text(message),
        reply_to_message_id=reply.message_id if reply else None,
        reply_to_user_id=reply_user.id if reply_user else None,
        reply_to_display_name=(reply_user.first_name if reply_user else "") or "",
        reply_to_username=reply_user.username if reply_user else None,
        telegram_message_id=message.message_id,
        language_code=user.language_code if user else None,
        media_bytes=media_bytes,
        media_kind=kind,
        media_marker=marker,
        forward_label=_forward_label(message),
        display_name=(user.first_name if user else "") or "",
        username=user.username if user else None,
        mentions=_mentions(message),
        reply_text=reply_text,
        bot_id=bot.id,
        bot_username=bot.username,
        media_mime=media_mime,
        media_file_id=file_id,
        media_file_size=file_size,
        media_duration=duration,
        message_date=message.date,
        reply_message_date=reply.date if reply is not None else None,
    )


def apply_prepared_media(request: TurnRequest, prepared: PreparedMedia) -> TurnRequest:
    if prepared.kind is None:
        return request
    return replace(
        request,
        media_kind=prepared.kind,
        media_bytes=prepared.data,
        media_bytes_list=prepared.frames,
        media_mime=prepared.mime or request.media_mime,
        media_marker=request.media_marker or ("[photo]" if prepared.kind == "photo" else "[video]"),
        media_file_id=prepared.file_id or request.media_file_id,
        media_file_size=prepared.file_size if prepared.file_size is not None else request.media_file_size,
        media_duration=prepared.duration if prepared.duration is not None else request.media_duration,
    )


def command_target(text: str) -> tuple[str, str | None]:
    """Return the command name and the bot username it was aimed at, if any."""
    first = (text or "").strip().split(maxsplit=1)[0] if text else ""
    if not first.startswith("/"):
        return "", None
    body = first[1:]
    if "@" in body:
        name, target = body.split("@", 1)
        return name.lower(), target.lower()
    return body.lower(), None


def command_aimed_elsewhere(text: str, bot: BotIdentity) -> bool:
    """True when ``/cmd@username`` names a bot other than the running one.

    Bare ``/cmd`` is for every bot in the chat. A mention must match
    ``bot.username`` from ``getMe`` (case-insensitive). An older handle such as
    ``@melvoice_bot`` is not this process when the live username is ``@mvsyukobot``.
    """
    _, target = command_target(text)
    if not target:
        return False
    return target != (bot.username or "").lower()
