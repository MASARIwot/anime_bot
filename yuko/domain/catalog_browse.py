"""Catalog browse cards and ask parsing. No I/O.

Reusable «menu → photo + short blurb → next / menu» shapes for any named set
(Primarchs, Genshin characters, factions, …). Providers supply the cards;
this module only holds value objects and ask detection.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from yuko.domain.tarot import looks_like_tarot_spread

_BOT_NOISE = re.compile(
    r"@?\b(?:yuko|юко|yoko|youko|юка|йоко)(?:_bot)?\b",
    re.IGNORECASE,
)
_POLL_NOISE = re.compile(r"\b(?:опитування|голосування|polls?)\b", re.IGNORECASE)

# Named sets the café already asks for. Primarchs are the first live example.
_GENSHIN = r"(?:геншин|геншін|genshin)(?:\s*impact|\s*імпакт\w*)?"
_TAROT = r"(?:таро|tarot)"
_CHAR_WORD = r"(?:персонаж\w*|character\w*)"
_CARD_WORD = r"(?:карт\w*|card\w*)"
_MENU_WORD = r"(?:меню|список|каталог|menu|list|board)"
_SAME_WORD = r"(?:те\s+сам\w*|так\s+сам\w*|аналогічн\w*|same(?:\s+thing)?)"

_SET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "warhammer40k:primarchs",
        re.compile(r"примарх|прімарх|primarch", re.IGNORECASE),
    ),
    (
        "genshin:characters",
        # Menu / «те саме для genshin» / character roster — not a lone named-photo ask.
        re.compile(
            rf"(?:"
            rf"{_CHAR_WORD}.{{0,32}}{_GENSHIN}|"
            rf"{_GENSHIN}.{{0,32}}{_CHAR_WORD}|"
            rf"{_MENU_WORD}.{{0,32}}{_GENSHIN}|"
            rf"{_GENSHIN}.{{0,32}}{_MENU_WORD}|"
            rf"{_SAME_WORD}.{{0,48}}{_GENSHIN}|"
            rf"{_GENSHIN}.{{0,48}}{_SAME_WORD}"
            rf")",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    (
        "tarot:cards",
        # Named tarot menu / card list — not a lore question about tarot.
        re.compile(
            rf"(?:"
            rf"{_MENU_WORD}.{{0,40}}{_TAROT}|"
            rf"{_TAROT}.{{0,40}}{_MENU_WORD}|"
            rf"{_CARD_WORD}.{{0,24}}{_TAROT}|"
            rf"{_TAROT}.{{0,24}}{_CARD_WORD}"
            rf")",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
)

_BROWSE_CUE = re.compile(
    r"(?:"
    r"меню|як\s+меню|список|каталог|"
    r"фото|фотк\w*|картинк\w*|зображен\w*|карт\w*|cards?|"
    r"покажи|дай|опиши|характер\w*|"
    r"те\s+сам\w*|так\s+сам\w*|аналогічн\w*|"
    r"menu|photos?|pictures?|images?|list|show|give|same(?:\s+thing)?"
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
    pick: str = ""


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
    if looks_like_tarot_spread(cleaned):
        return None
    if not _BROWSE_CUE.search(cleaned):
        return None
    for set_id, pattern in _SET_PATTERNS:
        if pattern.search(cleaned):
            return CatalogBrowseAsk(set_id=set_id, raw_text=cleaned)
    return None


def looks_like_catalog_browse(text: str) -> bool:
    return parse_catalog_browse_ask(text) is not None
