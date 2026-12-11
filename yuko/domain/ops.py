from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class Feedback:
    id: int
    user_id: int
    chat_id: int
    body: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class OpsEvent:
    id: int
    kind: str
    chat_id: int | None
    detail: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class PromptRule:
    id: int
    body: str
    active: bool
    source: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class MediaFile:
    content_key: str
    file_id: str
    created_at: datetime
