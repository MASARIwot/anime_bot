"""Catalog browse cards and ask parsing. No I/O.

Reusable «menu → photo + short blurb → next / menu» shapes for any named set
(Primarchs, Genshin characters, factions, …). Providers supply the cards;
this module only holds value objects and ask detection.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_BOT_NOISE = re.compile(
    r"@?\b(?:yuko|юко|yoko|youko|юка|йоко)(?:_bot)?\b",
    re.IGNORECASE,
)
_POLL_NOISE = re.compile(r"\b(?:опитування|голосування|polls?)\b", re.IGNORECASE)

# Named sets the café already asks for. Primarchs are the first live example.
_SET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "warhammer40k:primarchs",
        re.compile(r"примарх|прімарх|primarch", re.IGNORECASE),
    ),
    (
        "genshin:characters",
        re.compile(
            r"(?:персонаж\w*.{0,24}(?:геншин|геншін|genshin)|"
            r"(?:геншин|геншін|genshin).{0,24}персонаж\w*)",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
)

_BROWSE_CUE = re.compile(
    r"(?:"
    r"меню|як\s+меню|список|каталог|"
    r"фото|фотк\w*|картинк\w*|зображен\w*|"
    r"покажи|дай|опиши|характер\w*|"
    r"menu|photos?|pictures?|images?|list|show|give"
    r")",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class CatalogCard:
    """One browsable catalog item (character, unit, faction, …)."""

    key: str
    title: str
    blurb: str
    image_url: str | None = None
    source_url: str | None = None
    franchise_id: str = ""


@dataclass(frozen=True, slots=True)
class CatalogBrowseSet:
    """Ordered set of cards under one café title."""

    set_id: str
    title: str
    cards: tuple[CatalogCard, ...]
    franchise_id: str = ""


@dataclass(frozen=True, slots=True)
class CatalogBrowseAsk:
    set_id: str
    raw_text: str = ""


def parse_catalog_browse_ask(text: str) -> CatalogBrowseAsk | None:
    """Detect a named-set browse ask (menu / photos / list), not a poll."""
    raw = (text or "").strip()
    if not raw:
        return None
    cleaned = _BOT_NOISE.sub(" ", raw)
    cleaned = " ".join(cleaned.split())
    if not cleaned:
        return None
    if _POLL_NOISE.search(cleaned):
        return None
    if not _BROWSE_CUE.search(cleaned):
        return None
    for set_id, pattern in _SET_PATTERNS:
        if pattern.search(cleaned):
            return CatalogBrowseAsk(set_id=set_id, raw_text=cleaned)
    return None


def looks_like_catalog_browse(text: str) -> bool:
    return parse_catalog_browse_ask(text) is not None
