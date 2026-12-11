from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from yuko.domain.view import Screen


@dataclass(frozen=True, slots=True)
class PendingAction:
    id: str
    kind: str
    owner_user_id: int | None
    chat_id: int
    thread_id: int
    payload: dict[str, Any]
    prompt_message_id: int | None
    expires_at: datetime
    consumed_at: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class WatchTask:
    id: int
    owner_user_id: int
    chat_id: int
    origin_chat_id: int
    thread_id: int
    origin: str
    visibility: str
    status: str
    raw_request: str
    subject: str | None
    subject_kind: str | None
    query: str | None
    candidates: list[Any] | None
    cadence: str | None
    timezone: str
    local_hour: int
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_result_hash: str | None
    failure_count: int
    last_error: str | None
    locked_until: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class WatchRun:
    id: int
    task_id: int
    started_at: datetime
    finished_at: datetime | None
    status: str
    result_summary: str | None
    result_hash: str | None
    error: str | None
    delivered_message_id: int | None


@dataclass(frozen=True, slots=True)
class WatchPrompt:
    """Setup UI for a watch task. Handlers render it; services do not send it."""

    screen: Screen
    force_reply: Screen | None = None
    button_ids: tuple[str, ...] = ()
    reply_id: str | None = None
    private_in_group: bool = False
    group_notice: Screen | None = None
    task_id: int | None = None
    prompt_ids: tuple[str, ...] = field(default_factory=tuple)
