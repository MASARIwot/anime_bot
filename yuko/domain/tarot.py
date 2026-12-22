"""Tarot spread asks, seeds, and deterministic deals. No I/O."""

from __future__ import annotations

import hashlib
import random
import re
from collections.abc import Sequence
from dataclasses import dataclass

_BOT_NOISE = re.compile(
    r"@?\b(?:yuko|юко|yoko|youko|юка|йоко)(?:_bot)?\b",
    re.IGNORECASE,
)
_POLL_NOISE = re.compile(r"\b(?:опитування|голосування|polls?)\b", re.IGNORECASE)
_MENU_NOISE = re.compile(r"\b(?:меню|каталог|список|menu|list|board)\b", re.IGNORECASE)

_SPREAD_CUE = re.compile(
    r"(?:"
    r"розклад\w*|розклади|розкласти|"
    r"розкид\w*|розкинь|"
    r"витягн\w*|тягн\w*|"
    r"погада\w*|ворож\w*|"
    r"spread|reading|\bdeal\b|\bdraw\b"
    r")",
    re.IGNORECASE,
)
# «картинка» is a picture, not a card.
_TAROT_OR_CARDS = re.compile(r"(?:таро|tarot|карт(?!ин)\w*|cards?)", re.IGNORECASE)
_TAROT_WORD = re.compile(r"(?:таро|tarot)", re.IGNORECASE)
# Short asks that only make sense as a deal when tarot is named.
_TAROT_REQUEST = re.compile(
    r"(?:"
    r"\b(?:кинь|кидай|кинути|зроби|зробиш|давай|дай|хочу|глянь|подивись)\b|"
    r"\bна\s+(?:сьогодні|завтра|день|тиждень|місяць|рік|ніч)\b|"
    r"\b(?:for\s+today|do\s+(?:a\s+)?tarot|pull)\b"
    r")",
    re.IGNORECASE,
)
_TAROT_LORE = re.compile(
    r"(?:історі\w*|що\s+таке|чому|звідки|як\s+працю\w*|значенн\w*|означа\w*|"
    r"\bhistory\b|what\s+is|\bwhy\b|\bmeaning\b)",
    re.IGNORECASE,
)
_ONE_CARD = re.compile(
    r"(?:"
    r"одн\w*\s+карт\w*|"
    r"витягн\w*\s+карт\w*|"
    r"тягн\w*\s+карт\w*|"
    r"one\s+card|"
    r"draw\s+(?:a\s+)?card"
    r")",
    re.IGNORECASE,
)

THREE_CARD_COUNT = 3
ONE_CARD_COUNT = 1

# Used by the summary builder (spreads are hash-seeded, not model-written).
SPREAD_READING_GUIDANCE = (
    "Read Past / Now / Next together. Name the tension and the next step. "
    "Do not repeat each card gloss. Keep Ukrainian. Keep it short."
)

SPREAD_TTL_DAYS = 7
TAROT_SPREAD_KIND = "tarot_spread"

# Bare /taro or /taro@username, with optional trailing args.
_TARO_COMMAND = re.compile(r"^/taro(?:@[A-Za-z0-9_]+)?(?:\s|$)", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class TarotSpreadAsk:
    count: int
    raw_text: str = ""


@dataclass(frozen=True, slots=True)
class DealtCard:
    key: str
    reversed: bool


@dataclass(frozen=True, slots=True)
class TarotSpreadPrompt:
    """Buttons bound to one dealt spread message."""

    action_id: str


def _clean_ask(text: str) -> str:
    cleaned = _BOT_NOISE.sub(" ", text or "")
    return " ".join(cleaned.split()).strip()


def parse_tarot_spread_ask(text: str) -> TarotSpreadAsk | None:
    """Detect a deal/spread ask. Catalog menus and poll asks stay out."""
    raw = (text or "").strip()
    if _TARO_COMMAND.match(raw):
        return TarotSpreadAsk(count=THREE_CARD_COUNT, raw_text=raw)
    cleaned = _clean_ask(text)
    if not cleaned:
        return None
    if _POLL_NOISE.search(cleaned) or _MENU_NOISE.search(cleaned):
        return None
    spread = _SPREAD_CUE.search(cleaned) and _TAROT_OR_CARDS.search(cleaned)
    named = (
        _TAROT_WORD.search(cleaned)
        and _TAROT_REQUEST.search(cleaned)
        and not _TAROT_LORE.search(cleaned)
    )
    if not spread and not named:
        return None
    count = ONE_CARD_COUNT if _ONE_CARD.search(cleaned) else THREE_CARD_COUNT
    return TarotSpreadAsk(count=count, raw_text=cleaned)


def looks_like_tarot_spread(text: str) -> bool:
    return parse_tarot_spread_ask(text) is not None


def normalize_seed(text: str) -> str:
    return " ".join((text or "").split()).strip()


def spread_seed(
    *,
    ask_text: str,
    reply_text: str = "",
    reply_to_message_id: int | None = None,
) -> str:
    """Hash the replied-to message when the ask is a reply; otherwise the ask."""
    if reply_to_message_id is not None:
        replied = normalize_seed(reply_text)
        if replied:
            return replied
    return normalize_seed(ask_text)


def deal_from_seed(
    seed: str,
    keys: Sequence[str],
    *,
    count: int,
) -> tuple[DealtCard, ...]:
    """Same seed and deck order always deal the same cards and orientations."""
    if count < 1:
        raise ValueError("spread count must be at least 1")
    deck = list(keys)
    if count > len(deck):
        raise ValueError("spread count exceeds the deck")
    digest = hashlib.sha256(normalize_seed(seed).encode("utf-8")).digest()
    rng = random.Random(int.from_bytes(digest, "big"))
    rng.shuffle(deck)
    dealt: list[DealtCard] = []
    for key in deck[:count]:
        dealt.append(DealtCard(key=key, reversed=bool(rng.randrange(2))))
    return tuple(dealt)
