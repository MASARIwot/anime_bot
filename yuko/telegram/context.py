"""Build a TurnRequest from a Telegram message. Telegram objects stay here."""

from __future__ import annotations

from dataclasses import dataclass

from aiogram.types import Message

from dataclasses import replace

from yuko.domain.turn import Mention, TurnRequest
from yuko.telegram.media import PreparedMedia


@dataclass(frozen=True, slots=True)
class BotIdentity:
    id: int
    username: str


def _media_marker(message: Message) -> tuple[str, str | None]:
    if message.photo:
        return "[photo]", "photo"
    if message.video:
        return "[video]", "video"
    if message.animation:
        return "[animation]", "animation"
    if message.document:
        mime = message.document.mime_type or ""
        if mime.startswith("image/"):
            return "[photo]", "photo"
        return "[document]", "document"
    if message.audio:
        return "[audio]", "audio"
    if message.voice:
        return "[voice message]", "voice"
    if message.sticker:
        return "[sticker]", "sticker"
    return "", None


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


def turn_request_from_message(
    message: Message,
    *,
    bot: BotIdentity,
    media_bytes: bytes | None = None,
    media_mime: str | None = None,
) -> TurnRequest:
    marker, kind = _media_marker(message)
    user = message.from_user
    reply = message.reply_to_message
    reply_text = ""
    if reply is not None:
        reply_text = (reply.text or reply.caption or "").strip()
    return TurnRequest(
        chat_id=message.chat.id,
        user_id=user.id if user else 0,
        chat_type=str(message.chat.type),
        thread_id=thread_id_of(message),
        text=message_text(message),
        reply_to_message_id=reply.message_id if reply else None,
        reply_to_user_id=reply.from_user.id if reply and reply.from_user else None,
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
