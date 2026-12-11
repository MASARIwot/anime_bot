from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class User:
    user_id: int
    username: str | None
    first_name: str | None
    language_code: str | None
    preferred_language: str | None
    opted_out: bool
    opted_out_at: datetime | None
    created_at: datetime
    updated_at: datetime
