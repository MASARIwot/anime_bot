"""Occasional unnamed group asides: a short swear reaction or a grammar hint.

Lexical only: no model call. Ordinary unnamed chat stays silent. Named turns,
mentions, replies, catalog menus, and addressed flirts never enter this path.
Group copy stays PG-17 and never echoes the swear back.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from yuko.services.cafe_flirt import EXPLICIT_GROUP_MARKERS

# Clear filler / café swearing. Word tokens only, so «бляшанка» stays out.
_SWEAR = re.compile(
    r"(?:"
    r"\bбля(?:ть|дь|ха|дськ\w*)?\b|"
    r"\bсук[аиоуюі]\b|"
    r"\b(?:на|по|о|до)?ху[йяюєї]\w*\b|"
    r"\bп[іи]зд\w*\b|"
    r"\b[єї]б(?:ать|ав|ала|ане|аний|уч\w*|ну\w*)\b|"
    r"\bйоб\w*\b|"
    r"\bмудак\w*\b|"
    r"\bfuck(?:ing|ed|er)?\b|"
    r"\bshit\b|"
    r"\bbitch\b|"
    r"\basshole\b|"
    r"\bdamn\b"
    r")",
    re.IGNORECASE | re.UNICODE,
)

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
    "памяти": "пам'яті",
    "імя": "ім'я",
    "имя": "ім'я",
    "імени": "імені",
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

_UA_SWEAR_REPLIES: tuple[str, ...] = (
    "Чула тон. Тут все одно кав'ярня~",
    "Легше на слова — піна на лате вже здригнулась ☕",
    "Ну-ну. Матча й так гірка, без зайвих спецій.",
    "Ого. Тримаймо зал м'якшим, добре? ☕",
    "Емоцію записала. Далі можна й без цього~",
    "Кав'ярня чує. Спеції лишаємо для лате.",
)

_EN_SWEAR_REPLIES: tuple[str, ...] = (
    "Heard the tone. Still a café in here~",
    "Easy on the wording — the latte foam already jumped ☕",
    "Okay. Matcha is bitter enough without extra spice.",
    "Whoa. Keep the floor a bit softer, yeah? ☕",
    "Noted the mood. We can go on without that~",
)

# Tokens that must never appear in a group aside (swear echo or explicit).
_SWEAR_ECHO = (
    "бля",
    "сука",
    "хуй",
    "пизд",
    "пізд",
    "fuck",
    "shit",
    "bitch",
)


@dataclass(frozen=True, slots=True)
class GrammarFix:
    """One obvious correction found in the inbound line."""

    wrong: str
    right: str


def _normalize(text: str) -> str:
    return " ".join((text or "").lower().split())


def _stable_index(seed: str, size: int) -> int:
    if size <= 0:
        return 0
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % size


def looks_like_clear_swear(text: str) -> bool:
    """True when the line contains a clear swear token."""
    cleaned = _normalize(text)
    if not cleaned or cleaned.startswith("/"):
        return False
    return _SWEAR.search(cleaned) is not None


def obvious_grammar_fix(text: str) -> GrammarFix | None:
    """Return the first obvious Ukrainian grammar miss, or None."""
    raw = text or ""
    if not raw.strip() or raw.lstrip().startswith("/"):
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
    """True when the line has a clear, lexicon-level grammar miss."""
    return obvious_grammar_fix(text) is not None


def classify_group_aside(text: str) -> str | None:
    """``swear`` or ``grammar`` for an unnamed group aside. Else None.

    A swear wins when both are present: the reaction is about tone, and the
    shared cooldown still caps the chat.
    """
    if looks_like_clear_swear(text):
        return "swear"
    if looks_like_obvious_grammar(text):
        return "grammar"
    return None


def swear_aside_pool(language: str) -> tuple[str, ...]:
    """Canned group swear reactions for tests and the picker."""
    return _EN_SWEAR_REPLIES if language == "en" else _UA_SWEAR_REPLIES


def pick_swear_aside(language: str, *, seed: str) -> str:
    """Pick one short PG-17 swear reaction. ``seed`` keeps the choice testable."""
    pool = swear_aside_pool(language)
    return pool[_stable_index(seed, len(pool))]


def pick_grammar_aside(language: str, fix: GrammarFix) -> str:
    """One short café grammar hint. Never lectures."""
    if language == "en":
        return f"Tiny fix: better «{fix.right}»~"
    return f"Тихенька правка: краще «{fix.right}»~"


def aside_reply_is_pg17(text: str) -> bool:
    """True when a group aside stays clear of explicit content and swear echo."""
    lower = (text or "").lower()
    if any(marker in lower for marker in EXPLICIT_GROUP_MARKERS):
        return False
    return not any(token in lower for token in _SWEAR_ECHO)
