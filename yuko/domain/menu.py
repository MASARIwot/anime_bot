from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class MenuItem:
    section: str
    name: str
    price: str
    description: str
    updated_at: datetime
