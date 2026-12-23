from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class Sensitivity(StrEnum):
    ORDINARY = "ordinary"
    SENSITIVE = "sensitive"
    UNCERTAIN = "uncertain"


class SummaryKind(StrEnum):
    CHAT = "chat"
    USER = "user"
    CHAT_OPEN = "chat_open"


@dataclass(frozen=True, slots=True)
class Message:
    id: int
    chat_id: int
    thread_id: int
    user_id: int
    role: str
    content: str
    telegram_message_id: int | None
    embedding: list[float] | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class BotMessage:
    chat_id: int
    message_id: int
    user_id: int
    snippet: str
    created_at: datetime
    # The snippet is the whole message (a dealt spread), not its first characters.
    full_text: bool = False


@dataclass(frozen=True, slots=True)
class Fact:
    id: int
    user_id: int
    origin_chat_id: int
    scope: str
    key: str
    value: str
    sensitivity: str
    confirmed: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class Summary:
    id: int
    chat_id: int
    thread_id: int
    user_id: int | None
    kind: str
    from_message_id: int | None
    to_message_id: int | None
    summary: str
    embedding: list[float] | None
    created_at: datetime
