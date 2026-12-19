"""Repeated product-gap signals. Staff notes stay short and Ukrainian."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class GapKind(StrEnum):
    CATALOG_MISS = "catalog_miss"
    STEAM_MISS = "steam_miss"
    ENGLISH_ONLY_NEWS = "english_only_news"
    CAPABILITY_ASK = "capability_ask"


REPEAT_THRESHOLD = 3
WINDOW_DAYS = 7
NOTE_COOLDOWN_HOURS = 24

# Capability asks only. Bare "додай" is too wide for café chat and jokes.
_CAPABILITY_ASK = re.compile(
    r"(?is)(?:"
    r"додай(?:те)?\s+(?:будь\s+ласка\s+)?(?:функц|вміння|можлив|підтримк|команду)|"
    r"хочу\s+щоб\s+(?:ти\s+)?(?:вміла|могла)|"
    r"чому\s+(?:ти\s+)?не\s+(?:вмієш|можеш)|"
    r"навчис[ья]|"
    r"зроби\s+(?:так\s+)?щоб\s+(?:ти\s+)?(?:вміла|могла)|"
    r"(?:please\s+)?(?:can|could)\s+you\s+add|"
    r"please\s+add|"
    r"i\s+wish\s+you\s+could|"
    r"add\s+(?:a\s+)?(?:feature|support\s+for)|"
    r"why\s+can(?:'|no)?t\s+you"
    r")"
)

_NOTE_LINES: dict[GapKind, str] = {
    GapKind.CATALOG_MISS: "Юко: кілька разів не знайшла запис у каталозі франшизи.",
    GapKind.STEAM_MISS: "Юко: кілька разів не знайшла гру в Steam.",
    GapKind.ENGLISH_ONLY_NEWS: (
        "Юко: кілька разів питали українською новини гри, "
        "а офіційна стрічка була лише англійською."
    ),
    GapKind.CAPABILITY_ASK: "Юко: кілька разів просили додати вміння, якого ще немає.",
}

_KIND_LABEL: dict[GapKind, str] = {
    GapKind.CATALOG_MISS: "промах каталогу",
    GapKind.STEAM_MISS: "промах Steam",
    GapKind.ENGLISH_ONLY_NEWS: "новини лише англійською",
    GapKind.CAPABILITY_ASK: "запит на нову можливість",
}


@dataclass(frozen=True, slots=True)
class GapSignal:
    id: int
    kind: GapKind
    user_id: int
    chat_id: int
    created_at: datetime
    posted_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class FeedbackNote:
    chat_id: int
    text: str
    kind: GapKind
    count: int


def looks_like_capability_ask(text: str) -> bool:
    """True when the person is asking to add a missing capability."""
    sample = " ".join((text or "").split())
    if not sample:
        return False
    return _CAPABILITY_ASK.search(sample) is not None


def draft_gap_note(*, kind: GapKind, count: int, days: int = WINDOW_DAYS) -> str:
    """Two or three Ukrainian lines: the gap, its type, and a count."""
    lead = _NOTE_LINES[kind]
    label = _KIND_LABEL[kind]
    return f"{lead}\nТип: {label}. Кількість: {int(count)} за {int(days)} дн."
