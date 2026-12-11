from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True, slots=True)
class BlocklistKeyword:
    keyword: str
    added_by: int | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Report:
    id: int
    chat_id: int
    thread_id: int
    reporter_user_id: int
    reported_user_id: int
    reported_message_id: int | None
    reason: str | None
    reported_excerpt: str | None
    reported_opted_out: bool
    analysis: dict[str, Any] | None
    status: str
    moderation_chat_id: int | None
    moderation_message_id: int | None
    created_at: datetime
    resolved_at: datetime | None
    resolved_by: int | None


@dataclass(frozen=True, slots=True)
class Warn:
    id: int
    chat_id: int
    user_id: int
    username: str | None
    reason: str | None
    report_id: int | None
    created_by: int | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ModerationAction:
    id: int
    report_id: int
    action: str
    actor_user_id: int
    detail: str | None
    created_at: datetime
