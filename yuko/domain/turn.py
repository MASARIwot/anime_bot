"""Turn request and result types.

Handlers and the turn service are later steps. These types stay free of
Telegram objects so later layers can share them.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class TurnRequest:
    chat_id: int
    user_id: int
    chat_type: str
    thread_id: int
    text: str
    reply_to_message_id: int | None = None
    reply_to_user_id: int | None = None
    telegram_message_id: int | None = None
    language_code: str | None = None
    media_bytes: bytes | None = None
    media_kind: str | None = None


@dataclass(frozen=True, slots=True)
class OutgoingMessage:
    text: str
    sticker_file_id: str | None = None
    photo_file_id: str | None = None


@dataclass(frozen=True, slots=True)
class TurnResult:
    kind: str
    messages: tuple[OutgoingMessage, ...] = field(default_factory=tuple)
