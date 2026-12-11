from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class ChatType(StrEnum):
    PRIVATE = "private"
    GROUP = "group"
    SUPERGROUP = "supergroup"


class ChatStatus(StrEnum):
    ACTIVE = "active"
    LEFT = "left"
    KICKED = "kicked"


@dataclass(frozen=True, slots=True)
class Chat:
    chat_id: int
    chat_type: str
    title: str | None
    is_forum: bool
    status: str
    bot_is_admin: bool
    can_delete_messages: bool
    tone: str | None
    language_hint: str | None
    joined_at: datetime | None
    left_at: datetime | None
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ChatMember:
    chat_id: int
    user_id: int
    last_seen_at: datetime
