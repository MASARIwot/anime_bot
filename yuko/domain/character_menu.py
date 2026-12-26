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
# Compact ask: «меню з персонажами», «меню з усіма персонажами»,
# «menu with all the characters».
_CHARACTER_MENU_ASK = re.compile(
    r"(?:"
    r"\b(?:меню|menu)\s+"
    r"(?:(?:з|із|зі|для|of|with)\s+)?"
    r"(?:(?:the|всіх|усіх|всіма|усіма|all)\s+)?"
    r"(?:the\s+)?"
    r"(?:персонаж\w*|characters?)\b|"
    r"\b(?:персонаж\w*|characters?)\s+(?:меню|menu)\b|"
    r"\bcharacter\s+menu\b"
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
# Politeness can carry «не» without refusing the ask.
_POLITENESS = re.compile(
    r"(?:"
    r"якщо\s+не\s+важко|"
    r"if\s+you\s+don'?t\s+mind|"
    r"if\s+it'?s\s+not\s+too\s+much(?:\s+trouble)?"
    r")",
    re.IGNORECASE,
)
_NEGATION = re.compile(
    r"\b(?:не|ні|no|not|never|don't|dont|do\s+not)\b",
    re.IGNORECASE,
)
# Refusal after the phrase: «меню з персонажами не треба».
# Punctuation, thanks, or a pronoun still refuse. A named contrast
# such as «не треба напої» stays an ask.
_REFUSAL_PUNCT = r"[,:; .!?…—–-]"
_REFUSAL_FILLER = (
    rf"(?:{_REFUSAL_PUNCT}|будь\s+ласка|please|дякую|спасибі|thanks|thank\s+you|"
    r"мені|нам|його|її|це|it|this|that|me|us)"
)
_REFUSAL_AFTER_ASK = re.compile(
    rf"^\s*{_REFUSAL_PUNCT}*\s*(?:"
    r"не\s+(?:треба|потрібно|хочу|давай|давайте)|"
    r"(?:is\s+)?not\s+needed|"
    r"don'?t\s+want|"
    r"do\s+not\s+want|"
    r"no\s+need"
    r")"
    rf"(?:\s*{_REFUSAL_FILLER})*"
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
    before = _POLITENESS.sub(" ", cleaned[: match.start()])
    if _NEGATION.search(before):
        return False
    after = _POLITENESS.sub(" ", cleaned[match.end() :])
    if _REFUSAL_AFTER_ASK.search(after):
        return False
    if _LORE_OR_CHAT.search(cleaned):
        return False
    return True
