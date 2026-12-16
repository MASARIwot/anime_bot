"""Lemma and phrase blocklist matching, with a per-user nudge cooldown.

Café policy: public auto-nudges stay rare and light. Soft seed insults are
skipped so banter is not overwhelming; hard abuse / threats still nudge.
Staff-added keywords always count for auto-nudge.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

import pymorphy3

from yuko.db.blocklist_seed import SOFT_SEED_KEYWORDS
from yuko.i18n import catalog

_morph = pymorphy3.MorphAnalyzer(lang="uk")
_WORD_RE = re.compile(r"\b[а-яіїєґa-z]+\b", re.UNICODE)
NUDGE_COOLDOWN = timedelta(minutes=30)
# Playful scolding sticker for café nudges (must exist in stickers.json).
NUDGE_STICKER_MOOD = "shy"


def _lemma(word: str) -> str:
    if re.fullmatch(r"[a-z]+", word):
        return word
    return _morph.parse(word)[0].normal_form


def _collapse_letter_spacing(text: str) -> str:
    pattern = re.compile(r"\b(?:\w[.\*\-_]?\s){2,}\w\b", re.UNICODE)

    def squash(match: re.Match[str]) -> str:
        return re.sub(r"[\s.\*\-_]+", "", match.group(0))

    return pattern.sub(squash, text)


def normalize(text: str) -> str:
    text = text.lower()
    text = _collapse_letter_spacing(text)
    text = re.sub(r"[^\w\sіїєґ]", " ", text, flags=re.UNICODE)
    return text


def split_keywords(keywords: list[str]) -> tuple[set[str], list[str]]:
    lemmas: set[str] = set()
    phrases: list[str] = []
    for keyword in keywords:
        item = keyword.strip().lower()
        if not item:
            continue
        if " " in item:
            phrases.append(item)
        else:
            lemmas.add(_lemma(item))
    return lemmas, phrases


def matches_blocklist(text: str, keywords: list[str]) -> bool:
    norm = normalize(text)
    lemmas, phrases = split_keywords(keywords)
    # Normalize phrases too so apostrophes (вб'ю) match after punctuation stripping.
    if any(normalize(phrase) in norm for phrase in phrases if phrase.strip()):
        return True
    words = {_lemma(word) for word in _WORD_RE.findall(norm)}
    return bool(words & lemmas)


def auto_nudge_keywords(keywords: list[str]) -> list[str]:
    """Keywords that may trigger a public café nudge.

    Soft seed banter is filtered out. Anything staff added (not in the soft
    seed set) still nudges, including hard abuse terms from the default seed.
    """
    return [item for item in keywords if item.strip().lower() not in SOFT_SEED_KEYWORDS]


def should_auto_nudge(text: str, keywords: list[str]) -> bool:
    """True only for hard abuse / threats / staff-added terms — not mild ribbing."""
    return matches_blocklist(text, auto_nudge_keywords(keywords))


class NudgeCooldown:
    """Nudge cooldowns stay in process memory for one instance."""

    def __init__(self, cooldown: timedelta = NUDGE_COOLDOWN) -> None:
        self._cooldown = cooldown
        self._last: dict[int, datetime] = {}

    def allow(self, user_id: int, *, now: datetime | None = None) -> bool:
        current = now or datetime.now()
        last = self._last.get(user_id)
        if last is None or current - last > self._cooldown:
            self._last[user_id] = current
            return True
        return False


def nudge_text(language: str, name: str) -> str:
    safe = name.strip() or ("you" if language == "en" else "ти")
    return catalog(language).NUDGE.format(name=safe)
