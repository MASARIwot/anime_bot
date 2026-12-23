"""Lemma and phrase blocklist matching, with a per-user nudge cooldown.

Café policy: public auto-nudges stay rare and light. Soft seed insults are
skipped so banter is not overwhelming; hard abuse / threats still nudge.
Staff-added keywords always count for auto-nudge.

Flood detection is process-local: many messages in a short window open a
Support/moderation case (see ReportService.open_flood_case). Join-burst
detection is also process-local and alarms ops when many members join at once.
"""

from __future__ import annotations

import re
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pymorphy3

from yuko.db.blocklist_seed import SOFT_SEED_KEYWORDS
from yuko.services.cafe_nudge import (
    CAFE_NUDGE_MOODS,
    DEFAULT_NUDGE_MOOD,
    CafeNudge,
    pick_cafe_nudge,
)

_morph = pymorphy3.MorphAnalyzer(lang="uk")
_WORD_RE = re.compile(r"\b[а-яіїєґa-z]+\b", re.UNICODE)
NUDGE_COOLDOWN = timedelta(minutes=30)
# Default playful scolding sticker; pick_cafe_nudge may choose shy/clown too.
NUDGE_STICKER_MOOD = DEFAULT_NUDGE_MOOD
# Re-export for callers / tests.
__all__ = (
    "CAFE_NUDGE_MOODS",
    "CafeNudge",
    "DEFAULT_NUDGE_MOOD",
    "FLOOD_ALERT_COOLDOWN",
    "FLOOD_THRESHOLD",
    "FLOOD_WINDOW",
    "FloodHit",
    "FloodTracker",
    "JOIN_BURST_ALERT_COOLDOWN",
    "JOIN_BURST_THRESHOLD",
    "JOIN_BURST_WINDOW",
    "JoinBurstHit",
    "JoinBurstTracker",
    "NUDGE_COOLDOWN",
    "NUDGE_STICKER_MOOD",
    "NudgeCooldown",
    "auto_nudge_keywords",
    "matches_blocklist",
    "normalize",
    "nudge_text",
    "pick_cafe_nudge",
    "should_auto_nudge",
    "split_keywords",
)

# Group flood → Support alert (process-local; same shape as nudge cooldown).
FLOOD_THRESHOLD = 5
FLOOD_WINDOW = timedelta(seconds=10)
FLOOD_ALERT_COOLDOWN = timedelta(minutes=5)
# Raid-style joins: several new members in a short window.
JOIN_BURST_THRESHOLD = 8
JOIN_BURST_WINDOW = timedelta(seconds=60)
JOIN_BURST_ALERT_COOLDOWN = timedelta(minutes=10)


# Live chat misspells «дебіл». pymorphy keeps «дибіли» as «дибіл», so the
# seed lemma never hits unless the spelling is folded first.
_INSULT_STEMS = ("дибіл", "дебил")


def _lemma(word: str) -> str:
    if word.startswith(_INSULT_STEMS):
        return "дебіл"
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


def nudge_text(
    language: str,
    name: str,
    *,
    trigger_text: str = "",
    recent_context: str = "",
    seed: str | None = None,
) -> str:
    """Public café nudge line (varied; see ``pick_cafe_nudge``)."""
    return pick_cafe_nudge(
        language,
        name,
        trigger_text=trigger_text,
        recent_context=recent_context,
        seed=seed,
    ).text


@dataclass(frozen=True, slots=True)
class FloodHit:
    """Outcome of observing one inbound group message for flood."""

    count: int
    crossed: bool
    flooding: bool
    should_alert: bool


class FloodTracker:
    """Count recent messages per chat+user and decide when to alert Support.

    State stays in process memory for one instance (same as NudgeCooldown).
    """

    def __init__(
        self,
        *,
        threshold: int = FLOOD_THRESHOLD,
        window: timedelta = FLOOD_WINDOW,
        alert_cooldown: timedelta = FLOOD_ALERT_COOLDOWN,
    ) -> None:
        self._threshold = max(2, int(threshold))
        self._window = window
        self._alert_cooldown = alert_cooldown
        self._hits: dict[tuple[int, int], deque[datetime]] = defaultdict(deque)
        self._alerted_at: dict[tuple[int, int], datetime] = {}

    def observe(
        self,
        chat_id: int,
        user_id: int,
        *,
        now: datetime | None = None,
    ) -> FloodHit:
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        key = (int(chat_id), int(user_id))
        bucket = self._hits[key]
        bucket.append(current)
        cutoff = current - self._window
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        count = len(bucket)
        flooding = count >= self._threshold
        last_alert = self._alerted_at.get(key)
        cooled = last_alert is None or current - last_alert >= self._alert_cooldown
        should_alert = flooding and cooled
        if should_alert:
            self._alerted_at[key] = current
        return FloodHit(
            count=count,
            crossed=flooding and cooled,
            flooding=flooding,
            should_alert=should_alert,
        )


@dataclass(frozen=True, slots=True)
class JoinBurstHit:
    """Outcome of observing newly joined members in one chat."""

    count: int
    should_alert: bool


class JoinBurstTracker:
    """Count recent joins per chat. Process-local, same shape as FloodTracker."""

    def __init__(
        self,
        *,
        threshold: int = JOIN_BURST_THRESHOLD,
        window: timedelta = JOIN_BURST_WINDOW,
        alert_cooldown: timedelta = JOIN_BURST_ALERT_COOLDOWN,
    ) -> None:
        self._threshold = max(2, int(threshold))
        self._window = window
        self._alert_cooldown = alert_cooldown
        self._hits: dict[int, deque[tuple[datetime, int]]] = defaultdict(deque)
        self._alerted_at: dict[int, datetime] = {}

    def observe(
        self,
        chat_id: int,
        joined: int = 1,
        *,
        user_ids: tuple[int, ...] = (),
        now: datetime | None = None,
    ) -> JoinBurstHit:
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        key = int(chat_id)
        bucket = self._hits[key]
        cutoff = current - self._window
        while bucket and bucket[0][0] <= cutoff:
            bucket.popleft()
        seen = {user_id for _stamp, user_id in bucket if user_id}
        newcomers = [int(user_id) for user_id in user_ids if int(user_id)]
        if newcomers:
            for user_id in newcomers:
                if user_id in seen:
                    continue
                bucket.append((current, user_id))
                seen.add(user_id)
        else:
            for index in range(max(0, int(joined))):
                bucket.append((current, -(index + 1)))
        count = len(bucket)
        last_alert = self._alerted_at.get(key)
        cooled = last_alert is None or current - last_alert >= self._alert_cooldown
        should_alert = count >= self._threshold and cooled
        if should_alert:
            self._alerted_at[key] = current
        return JoinBurstHit(count=count, should_alert=should_alert)
