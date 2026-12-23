"""Rare group reaction to a clear swear. Lexical only: no model call.

A line with мат gets one short café remark. The reply never repeats the swear.
Named turns, mentions, and replies to her stay on the ordinary reply path.
A line that calls or @mentions another member stays quiet. A reply to someone
else's post can still get the remark: the swear is in the room, even when the
comment is attached to that post.
"""

from __future__ import annotations

import hashlib
import re

from yuko.services.cafe_flirt import EXPLICIT_GROUP_MARKERS

# Clear filler / café swearing. Word tokens only, so «бляшанка» stays out.
_SWEAR = re.compile(
    r"(?:"
    r"\bбля(?:ть|дь|ха|дськ\w*)?\b|"
    r"\bсук[аиоуюі]\b|"
    r"\b(?:на|по|о|до)?ху[йяюєї]\w*\b|"
    r"\bхул[іиє]\w*\b|"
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
_QUOTE = re.compile(r"[«»\"“”„]|^\s*>")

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

# Tokens that must never appear in a group swear reaction.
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


def _normalize(text: str) -> str:
    return " ".join((text or "").lower().split())


def _stable_index(seed: str, size: int) -> int:
    if size <= 0:
        return 0
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % size


def looks_like_clear_swear(text: str) -> bool:
    """True when the line contains a clear swear token.

    Commands and quoted lines stay out, so a pasted headline does not draw a remark.
    """
    raw = text or ""
    cleaned = _normalize(raw)
    if not cleaned or cleaned.startswith("/"):
        return False
    if _QUOTE.search(raw):
        return False
    return _SWEAR.search(cleaned) is not None


def swear_aside_pool(language: str) -> tuple[str, ...]:
    """Canned group swear reactions for tests and the picker."""
    return _EN_SWEAR_REPLIES if language == "en" else _UA_SWEAR_REPLIES


def pick_swear_aside(language: str, *, seed: str) -> str:
    """Pick one short PG-17 swear reaction. ``seed`` keeps the choice testable."""
    pool = swear_aside_pool(language)
    return pool[_stable_index(seed, len(pool))]


def swear_reply_is_clean(text: str) -> bool:
    """True when a group swear reaction stays clear of explicit content and echo."""
    lower = (text or "").lower()
    if any(marker in lower for marker in EXPLICIT_GROUP_MARKERS):
        return False
    return not any(token in lower for token in _SWEAR_ECHO)
