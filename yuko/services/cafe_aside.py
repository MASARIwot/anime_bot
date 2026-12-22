"""Rare unnamed group grammar hint for an obvious Ukrainian miss.

Lexical only: no model call. Only a line spoken to the room can get one; the
gate keeps lines for her or for another member out, and caps how often a hint
lands. Russian lines and quotes never get "corrected" into non-words. There is
no unsolicited swear remark: café swearing is punctuation, and hard abuse stays
on the blocklist nudge and ``/report``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from yuko.services.cafe_flirt import EXPLICIT_GROUP_MARKERS

# Obvious missing labial apostrophes. Lexicon only — no fuzzy spelling model.
_APOSTROPHE_FIXES: dict[str, str] = {
    "мясо": "м'ясо",
    "мяса": "м'яса",
    "мясом": "м'ясом",
    "мята": "м'ята",
    "мяти": "м'яти",
    "пять": "п'ять",
    "пяти": "п'яти",
    "память": "пам'ять",
    "памяті": "пам'яті",
    "імя": "ім'я",
    "сімя": "сім'я",
    "девять": "дев'ять",
    "девяти": "дев'яти",
    "звязок": "зв'язок",
    "звязку": "зв'язку",
    "пятниця": "п'ятниця",
    "пятниці": "п'ятниці",
    "мякий": "м'який",
    "мяка": "м'яка",
    "мяке": "м'яке",
    "обовязок": "обов'язок",
    "обовязково": "обов'язково",
}

# Ukrainian 3rd-person / infinitive ends in -ться. Bare -тся is a clear miss.
_WRONG_TSYA = re.compile(r"\b([а-яіїєґ]{2,}т)ся\b", re.IGNORECASE | re.UNICODE)
_WORD = re.compile(r"[а-яіїєґ']+", re.IGNORECASE | re.UNICODE)

# Positive Ukrainian evidence. A line without one of these letters may be
# Russian («пять минут»), and the lexicon would "fix" it into a non-word.
_UKRAINIAN_LETTER = re.compile(r"[іїєґ]", re.IGNORECASE)
_RUSSIAN_LETTER = re.compile(r"[ыэъё]", re.IGNORECASE)
_RUSSIAN_WORD = re.compile(
    r"(?<!\w)(?:это|что|как|он|его|мне|тебя|сейчас|только|очень|есть|нет|ещё|еще|"
    r"где|кто|почему|когда|и|в общем|кажется|вообще)(?!\w)",
    re.IGNORECASE,
)
_QUOTE = re.compile(r"[«»\"“”„]|^\s*>")


@dataclass(frozen=True, slots=True)
class GrammarFix:
    """One obvious correction found in the inbound line."""

    wrong: str
    right: str


def looks_ukrainian(text: str) -> bool:
    """True when the line carries Ukrainian letters and no Russian tells."""
    raw = text or ""
    if not _UKRAINIAN_LETTER.search(raw):
        return False
    return not (_RUSSIAN_LETTER.search(raw) or _RUSSIAN_WORD.search(raw))


def obvious_grammar_fix(text: str) -> GrammarFix | None:
    """Return the first obvious Ukrainian grammar miss, or None.

    Commands, quotes, and lines that are not clearly Ukrainian never get one.
    """
    raw = text or ""
    if not raw.strip() or raw.lstrip().startswith("/"):
        return None
    if _QUOTE.search(raw) or not looks_ukrainian(raw):
        return None
    lower = raw.lower()
    for match in _WORD.finditer(lower):
        word = match.group(0)
        fixed = _APOSTROPHE_FIXES.get(word)
        if fixed is not None:
            return GrammarFix(wrong=word, right=fixed)
    tsya = _WRONG_TSYA.search(lower)
    if tsya is not None:
        wrong = tsya.group(0)
        return GrammarFix(wrong=wrong, right=f"{tsya.group(1)}ься")
    return None


def looks_like_obvious_grammar(text: str) -> bool:
    """True when the line has a clear, lexicon-level Ukrainian grammar miss."""
    return obvious_grammar_fix(text) is not None


def pick_grammar_aside(fix: GrammarFix) -> str:
    """One short café grammar hint, always in Ukrainian. Never lectures."""
    return f"Тихенька правка: краще «{fix.right}»~"


def aside_reply_is_pg17(text: str) -> bool:
    """True when a group aside stays clear of explicit content."""
    lower = (text or "").lower()
    return not any(marker in lower for marker in EXPLICIT_GROUP_MARKERS)
