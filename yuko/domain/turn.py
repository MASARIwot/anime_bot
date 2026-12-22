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
    message_date: datetime | None = None
    reply_message_date: datetime | None = None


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
    steps: tuple[str, ...] = ()
    reply_to_user_message: bool = True
    confirmations: tuple[ConfirmationPrompt, ...] = ()
    chat_type: str = ""
    screen: Screen | None = None
    watch_prompt: WatchPrompt | None = None
    poll_prompt: PollPrompt | None = None
    tarot_prompt: TarotSpreadPrompt | None = None
    staff_case: Any | None = None
