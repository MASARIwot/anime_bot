"""Unnamed character-menu asks. No I/O.

«меню з персонажами» names no live catalog set, so it is not catalog browse.
Named Genshin / Primarch / tarot menus stay on ``parse_catalog_browse_ask``.
The matcher wants a compact menu ask, not any line that mentions both words.
"""

from __future__ import annotations

import re

_BOT_NOISE = re.compile(
    r"@?\b(?:yuko|юко|yoko|youko|юка|йоко)(?:_bot)?\b",
    re.IGNORECASE,
)
# Compact ask: «меню з персонажами», «меню персонажів», «character menu».
_CHARACTER_MENU_ASK = re.compile(
    r"(?:"
    r"(?:меню|menu)\s+(?:з\s+|із\s+|of\s+)?(?:персонаж\w*|characters?)|"
    r"(?:персонаж\w*|characters?)\s+(?:меню|menu)|"
    r"character\s+menu|"
    r"menu\s+of\s+characters"
    r")",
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
_NEGATION = re.compile(
    r"\b(?:не|ні|немає|don't|do\s+not|dont|never)\b",
    re.IGNORECASE,
)
_LORE_OR_CHAT = re.compile(
    r"(?:"
    r"що\s+таке|що\s+це|чому|навіщо|історія|"
    r"говорили|казали|згадували|"
    r"what\s+is|why\b|were\s+talking"
    r")",
    re.IGNORECASE,
)
_MAX_ASK_WORDS = 16


def looks_like_unnamed_character_menu_ask(text: str) -> bool:
    """True for a compact «меню з персонажами» ask, not ordinary chat."""
    cleaned = _BOT_NOISE.sub(" ", text or "")
    cleaned = " ".join(cleaned.split()).strip()
    if not cleaned:
        return False
    if len(cleaned.split()) > _MAX_ASK_WORDS:
        return False
    if not _CHARACTER_MENU_ASK.search(cleaned):
        return False
    if _NAMED_SET.search(cleaned):
        return False
    if _POLL_OR_BUTTON.search(cleaned):
        return False
    if _CAFE_BOARD.search(cleaned):
        return False
    if _NEGATION.search(cleaned) or _LORE_OR_CHAT.search(cleaned):
        return False
    return True
