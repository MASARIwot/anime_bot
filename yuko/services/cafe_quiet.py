"""Classify a hello or thanks, and write a short Ukrainian join greeting.

Lexical only: no model call. Ordinary café lines stay without a reaction.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone

from yuko.domain.cafe import (
    HELLO_REACTION,
    THANKS_REACTION,
    JoinedPerson,
    QuietReaction,
)
from yuko.i18n import catalog
from yuko.settings import ConfigLoader

_NAME_NOISE = re.compile(
    r"@?\b(?:yuko|юко|yoko|youko|юка|йоко)(?:_bot)?\b",
    re.IGNORECASE,
)
_NON_WORD = re.compile(r"[^\w\sіїєґ']+", re.UNICODE)

_HELLO_PHRASES = frozenset(
    {
        "привіт",
        "привіт усім",
        "привіт всім",
        "вітаю",
        "вітаю всіх",
        "хай",
        "хелло",
        "хелоу",
        "здоров",
        "здоровенькі були",
        "добрий ранок",
        "доброго ранку",
        "добрий день",
        "доброго дня",
        "добрий вечір",
        "доброго вечора",
        "hello",
        "hi",
        "hey",
        "hiya",
        "good morning",
        "good afternoon",
        "good evening",
    }
)
_THANKS_PHRASES = frozenset(
    {
        "дякую",
        "дякую тобі",
        "дякую вам",
        "дуже дякую",
        "щиро дякую",
        "спасибі",
        "дяки",
        "thanks",
        "thank you",
        "thankyou",
        "thx",
        "ty",
        "tysm",
        "many thanks",
    }
)
_THANKS_PREFIXES = (
    "дякую",
    "спасибі",
    "thanks",
    "thank you",
    "thx",
)
_HELLO_PREFIXES = (
    "привіт",
    "вітаю",
    "hello",
    "добрий ранок",
    "доброго ранку",
    "добрий день",
    "доброго дня",
    "добрий вечір",
    "доброго вечора",
    "good morning",
    "good evening",
)
_MAX_SHORT = 40
_GREET_WINDOW = timedelta(minutes=5)
_GROUP_TYPES = frozenset({"group", "supergroup"})


def normalize_gesture_text(text: str) -> str:
    """Lowercase, drop the bot's name, and collapse punctuation."""
    cleaned = _NAME_NOISE.sub(" ", text or "")
    cleaned = cleaned.casefold().replace("ё", "е")
    cleaned = _NON_WORD.sub(" ", cleaned)
    return " ".join(cleaned.split())


def classify_quiet_reaction(text: str) -> QuietReaction | None:
    """Return one hello or thanks reaction. Any other line stays silent."""
    raw = (text or "").strip()
    if not raw or raw.startswith("/"):
        return None
    if "?" in raw:
        return None
    normalized = normalize_gesture_text(raw)
    if not normalized:
        return None
    if normalized in _THANKS_PHRASES:
        return QuietReaction(kind="thanks", emoji=THANKS_REACTION)
    if normalized in _HELLO_PHRASES:
        return QuietReaction(kind="hello", emoji=HELLO_REACTION)
    if len(normalized) > _MAX_SHORT:
        return None
    if any(normalized == prefix or normalized.startswith(prefix + " ") for prefix in _THANKS_PREFIXES):
        return QuietReaction(kind="thanks", emoji=THANKS_REACTION)
    tokens = normalized.split()
    if any(normalized == prefix or normalized.startswith(prefix + " ") for prefix in _HELLO_PREFIXES):
        if len(tokens) <= 4:
            return QuietReaction(kind="hello", emoji=HELLO_REACTION)
    return None


def join_greeting_text(name: str, *, language: str = "uk") -> str:
    """Short café welcome plus a hint. Live traffic is Ukrainian; EN catalog stays available."""
    guest = " ".join((name or "").split()) or ("гість" if language != "en" else "friend")
    return catalog(language).JOIN_GREETING.format(name=guest)


def is_cafe_group(chat_type: str) -> bool:
    return chat_type in _GROUP_TYPES


def is_staff_chat(config: ConfigLoader | None, chat_id: int) -> bool:
    """Moderation, alarm, maintenance, and feedback chats are staff rooms."""
    if config is None:
        return False
    ids = {config.moderation_chat_id, config.maintenance_chat_id, config.alarm_chat_id}
    if config.feedback_chat_id is not None:
        ids.add(config.feedback_chat_id)
    return int(chat_id) in ids


class JoinGreetingLog:
    """Remember a recent welcome so chat_member and new_chat_members greet once."""

    def __init__(self, *, window: timedelta = _GREET_WINDOW) -> None:
        self._window = window
        self._seen: dict[tuple[int, int], datetime] = {}

    def claim(self, chat_id: int, user_id: int, *, now: datetime | None = None) -> bool:
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        key = (int(chat_id), int(user_id))
        stamp = self._seen.get(key)
        if stamp is not None and current - stamp < self._window:
            return False
        self._seen[key] = current
        self._prune(current)
        return True

    def _prune(self, now: datetime) -> None:
        stale = [key for key, stamp in self._seen.items() if now - stamp >= self._window]
        for key in stale:
            del self._seen[key]


def humans_to_greet(
    people: Iterable[JoinedPerson],
    *,
    self_id: int,
    burst: bool,
) -> tuple[JoinedPerson, ...]:
    """A normal human join greets. Bots, Yuko, and a join burst do not."""
    if burst:
        return ()
    found: list[JoinedPerson] = []
    seen: set[int] = set()
    for person in people:
        if person.user_id <= 0 or person.user_id == self_id or person.is_bot:
            continue
        if person.user_id in seen:
            continue
        seen.add(person.user_id)
        found.append(person)
    return tuple(found)
