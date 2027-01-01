"""Turn request and result types.

These types stay free of Telegram objects so handlers and services can share them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from yuko.domain.poll import PollPrompt
from yuko.domain.tarot import TarotSpreadPrompt
from yuko.domain.view import ConfirmationPrompt, Screen
from yuko.domain.watch import WatchPrompt


@dataclass(frozen=True, slots=True)
class Mention:
    """A mention extracted by the handler. Usernames omit the leading @."""

    username: str | None = None
    user_id: int | None = None


@dataclass(frozen=True, slots=True)
class TurnRequest:
    chat_id: int
    user_id: int
    chat_type: str
    thread_id: int
    text: str
    reply_to_message_id: int | None = None
    reply_to_user_id: int | None = None
    reply_to_display_name: str = ""
    reply_to_username: str | None = None
    telegram_message_id: int | None = None
    language_code: str | None = None
    media_bytes: bytes | None = None
    media_kind: str | None = None
    media_marker: str = ""
    forward_label: str = ""
    display_name: str = ""
    username: str | None = None
    mentions: tuple[Mention, ...] = ()
    reply_text: str = ""
    bot_id: int = 0
    bot_username: str = ""
    media_bytes_list: tuple[bytes, ...] = ()
    media_mime: str | None = None
    media_file_id: str | None = None
    media_file_size: int | None = None
    media_duration: int | None = None
    message_date: datetime | None = None
    reply_message_date: datetime | None = None
    # A «Ще раз» tap reruns the stored turn without logging the line again.
    rerun: bool = False

    @property
    def replies_to_bot(self) -> bool:
        """Whether this message is a Telegram reply to one of the bot's own messages."""
        return bool(self.bot_id) and self.reply_to_user_id == self.bot_id


REPLY_RETRY_KIND = "reply_retry"
REPLY_RETRY_VERB = "retry"


def turn_request_payload(request: TurnRequest) -> dict[str, Any]:
    """JSON-safe snapshot of a turn, without media bytes."""
    return {
        "chat_id": request.chat_id,
        "user_id": request.user_id,
        "chat_type": request.chat_type,
        "thread_id": request.thread_id,
        "text": request.text,
        "reply_to_message_id": request.reply_to_message_id,
        "reply_to_user_id": request.reply_to_user_id,
        "reply_to_display_name": request.reply_to_display_name,
        "reply_to_username": request.reply_to_username,
        "telegram_message_id": request.telegram_message_id,
        "language_code": request.language_code,
        "media_kind": request.media_kind,
        "media_marker": request.media_marker,
        "forward_label": request.forward_label,
        "display_name": request.display_name,
        "username": request.username,
        "mentions": [
            {"username": mention.username, "user_id": mention.user_id}
            for mention in request.mentions
        ],
        "reply_text": request.reply_text,
        "bot_id": request.bot_id,
        "bot_username": request.bot_username,
        "media_mime": request.media_mime,
        "media_file_id": request.media_file_id,
        "media_file_size": request.media_file_size,
        "media_duration": request.media_duration,
        "message_date": request.message_date.isoformat() if request.message_date else None,
        "reply_message_date": (
            request.reply_message_date.isoformat() if request.reply_message_date else None
        ),
    }


def turn_request_from_payload(payload: dict[str, Any]) -> TurnRequest:
    """Rebuild a turn from ``turn_request_payload`` and mark it as a rerun."""
    mentions = tuple(
        Mention(username=item.get("username"), user_id=item.get("user_id"))
        for item in payload.get("mentions") or ()
        if isinstance(item, dict)
    )
    return TurnRequest(
        chat_id=int(payload["chat_id"]),
        user_id=int(payload["user_id"]),
        chat_type=str(payload.get("chat_type") or "private"),
        thread_id=int(payload.get("thread_id") or 0),
        text=str(payload.get("text") or ""),
        reply_to_message_id=_optional_int(payload.get("reply_to_message_id")),
        reply_to_user_id=_optional_int(payload.get("reply_to_user_id")),
        reply_to_display_name=str(payload.get("reply_to_display_name") or ""),
        reply_to_username=payload.get("reply_to_username"),
        telegram_message_id=_optional_int(payload.get("telegram_message_id")),
        language_code=payload.get("language_code"),
        media_kind=payload.get("media_kind"),
        media_marker=str(payload.get("media_marker") or ""),
        forward_label=str(payload.get("forward_label") or ""),
        display_name=str(payload.get("display_name") or ""),
        username=payload.get("username"),
        mentions=mentions,
        reply_text=str(payload.get("reply_text") or ""),
        bot_id=int(payload.get("bot_id") or 0),
        bot_username=str(payload.get("bot_username") or ""),
        media_mime=payload.get("media_mime"),
        media_file_id=payload.get("media_file_id"),
        media_file_size=_optional_int(payload.get("media_file_size")),
        media_duration=_optional_int(payload.get("media_duration")),
        message_date=_optional_datetime(payload.get("message_date")),
        reply_message_date=_optional_datetime(payload.get("reply_message_date")),
        rerun=True,
    )


def _optional_int(value: object) -> int | None:
    if value is None or value == "":
        return None
    return int(value)


def _optional_datetime(value: object) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


@dataclass(frozen=True, slots=True)
class OutgoingMessage:
    text: str
    sticker_file_id: str | None = None
    photo_file_id: str | None = None
    photo_url: str | None = None
    photo_path: str | None = None
    sticker_mood: str | None = None
    html: bool = False
    disable_preview: bool = False
    # Plain text a reply to this message should see in full (a whole tarot spread),
    # instead of the first characters of ``text``.
    reply_context: str = ""


@dataclass(frozen=True, slots=True)
class RememberCandidate:
    key: str
    value: str
    sensitivity: str | None = None


@dataclass(frozen=True, slots=True)
class ReplyDraft:
    text: str
    sticker: str | None = None
    remember: tuple[RememberCandidate, ...] = ()
    anime_image: str | None = None
    language: str = "uk"


@dataclass(frozen=True, slots=True)
class TurnResult:
    kind: str
    messages: tuple[OutgoingMessage, ...] = field(default_factory=tuple)
    chat_id: int | None = None
    thread_id: int = 0
    user_id: int | None = None
    language: str = "uk"
    sticker_mood: str | None = None
    poster_title: str | None = None
    poster_url: str | None = None
    poster_caption: str | None = None
    poster_credit: str | None = None
    steps: tuple[str, ...] = ()
    reply_to_user_message: bool = True
    confirmations: tuple[ConfirmationPrompt, ...] = ()
    chat_type: str = ""
    screen: Screen | None = None
    watch_prompt: WatchPrompt | None = None
    poll_prompt: PollPrompt | None = None
    tarot_prompt: TarotSpreadPrompt | None = None
    staff_case: Any | None = None
