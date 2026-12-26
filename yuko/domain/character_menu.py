"""Unnamed character-menu asks. No I/O.

«меню з персонажами» names no live catalog set, so it is not catalog browse.
Named Genshin / Primarch / tarot menus stay on ``parse_catalog_browse_ask``.
"""

from __future__ import annotations

import re

_BOT_NOISE = re.compile(
    r"@?\b(?:yuko|юко|yoko|youko|юка|йоко)(?:_bot)?\b",
    re.IGNORECASE,
)
_MENU_WORD = re.compile(r"\b(?:меню|menu)\b", re.IGNORECASE)
_CHARACTER_WORD = re.compile(
    r"\b(?:персонаж\w*|characters?)\b",
    re.IGNORECASE,
)
# Live named sets and other franchise catalogs. A named roster stays on its
# own path; this matcher is only the unnamed «which characters?» ask.
_NAMED_SET = re.compile(
    r"(?:"
    r"примарх|прімарх|primarch|"
    r"геншин|геншін|genshin|"
    r"таро|tarot|"
    r"стар\s*рейл|star\s*rail|хонкай|honkai|"
    r"вархам+ер|warhammer|\b40k\b"
    r")",
    re.IGNORECASE,
)
_POLL_OR_BUTTON = re.compile(
    r"\b(?:опитування|голосування|polls?|кнопк\w*|кнопочк\w*|buttons?)\b",
    re.IGNORECASE,
)
_CAFE_BOARD = re.compile(
    r"(?:кав['’]?ярн|cafe|coffee|/menu\b)",
    re.IGNORECASE,
)


def looks_like_unnamed_character_menu_ask(text: str) -> bool:
    """True for «меню з персонажами» with no named roster, poll, or café board."""
    cleaned = _BOT_NOISE.sub(" ", text or "")
    cleaned = " ".join(cleaned.split()).strip()
    if not cleaned:
        return False
    if not _MENU_WORD.search(cleaned) or not _CHARACTER_WORD.search(cleaned):
        return False
    if _NAMED_SET.search(cleaned):
        return False
    if _POLL_OR_BUTTON.search(cleaned):
        return False
    if _CAFE_BOARD.search(cleaned):
        return False
    return True
