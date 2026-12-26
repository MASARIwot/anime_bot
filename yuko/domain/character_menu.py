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
# Compact ask: «меню з персонажами», «меню всіх персонажів», «menu with characters».
_CHARACTER_MENU_ASK = re.compile(
    r"(?:"
    r"(?:меню|menu)\s+"
    r"(?:(?:з|із|зі|для|of|with)\s+)?"
    r"(?:(?:the|всіх|усіх|all)\s+)?"
    r"(?:персонаж\w*|characters?)|"
    r"(?:персонаж\w*|characters?)\s+(?:меню|menu)|"
    r"character\s+menu"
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
# Refusal sits on the ask itself: «не давай меню», «no character menu».
# Politeness such as «якщо не важко» and a later contrast stay asks.
_NEGATION_BEFORE_ASK = re.compile(
    r"(?:"
    r"\b(?:не|ні|no|not|never|don't|dont)\b|"
    r"\bdo\s+not\b"
    r")"
    r"(?:\s+(?:"
    r"треба|потрібно|варто|можна|"
    r"давай|дай|дайте|покажи|відкрий|"
    r"give|show|open|send|"
    r"the|a|an|мені|нам|me|us|please"
    r"))*"
    r"\s*$",
    re.IGNORECASE,
)
_LORE_OR_CHAT = re.compile(
    r"(?:"
    r"що\s+таке|що\s+це|чому|навіщо|історія|"
    r"говорили|казали|згадували|обговор\w*|"
    r"what\s+is|why\b|were\s+talking|"
    r"discuss(?:ed|ing)?|talking\s+about"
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
    match = _CHARACTER_MENU_ASK.search(cleaned)
    if match is None:
        return False
    if _NAMED_SET.search(cleaned):
        return False
    if _POLL_OR_BUTTON.search(cleaned):
        return False
    if _CAFE_BOARD.search(cleaned):
        return False
    if _NEGATION_BEFORE_ASK.search(cleaned[: match.start()]):
        return False
    if _LORE_OR_CHAT.search(cleaned):
        return False
    return True
