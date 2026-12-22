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

# «розклад» is also a bus schedule and «тягнути» is any pull, so these stems
# only count next to a tarot noun.
_SPREAD_CUE = re.compile(
    r"\b(?:"
    r"розклад\w*|розклас\w*|розкид\w*|розкин\w*|"
    r"витягн\w*|витягай\w*|тягн\w*|тягни|"
    r"погада\w*|гада\w*|поворож\w*|ворожи\w*|"
    r"spread|reading|deal|draw|pull"
    r")\b",
    re.IGNORECASE,
)
_TAROT_WORD = re.compile(r"\b(?:таро|tarot)\b", re.IGNORECASE)
# Without a tarot noun, only an imperative deal verb directly before a card noun
# counts («розкинь карти», «витягни мені одну карту»). «картоплю», «картинку»,
# «на карті», «картка» and «credit cards» are not card nouns in this position.
_CARD_DEAL_VERB = (
    r"(?:розклади|розкладіть|розкинь|розкиньте|розкидай|розкидайте|розкласти|"
    r"погадай|погадайте|витягни|витягніть|тягни|тягніть|draw|pull)"
)
_CARD_FILLER = r"(?:мені|нам|на|одну|три|me|us|a|one|three|\d)"
_CARD_NOUN = r"(?:карт(?:а|и|у|ою|ами|ах)?|cards?)"
_CARD_DEAL = re.compile(
    rf"\b{_CARD_DEAL_VERB}(?:\s+{_CARD_FILLER})*\s+{_CARD_NOUN}\b",
    re.IGNORECASE,
)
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
    r"\b(?:історі\w*|що\s+таке|чому|звідки|як\s+працю\w*|значенн\w*|означа\w*|"
    r"history|what\s+is|why|meaning)\b",
    re.IGNORECASE,
)
_ONE_CARD = re.compile(
    r"\b(?:"
    r"одн\w*\s+карт[уа]|"
    r"(?:витягн|тягн|тягни)\w*(?:\s+мені)?\s+карт[уа]|"
    r"one\s+card|"
    r"(?:draw|pull)\s+(?:me\s+)?(?:a\s+)?card"
    r")\b",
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


def _names_tarot_deal(cleaned: str) -> bool:
    if not _TAROT_WORD.search(cleaned) or _TAROT_LORE.search(cleaned):
        return False
    return bool(_SPREAD_CUE.search(cleaned) or _TAROT_REQUEST.search(cleaned))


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
    if not (_names_tarot_deal(cleaned) or _CARD_DEAL.search(cleaned)):
        return None
    count = ONE_CARD_COUNT if _ONE_CARD.search(cleaned) else THREE_CARD_COUNT
    return TarotSpreadAsk(count=count, raw_text=cleaned)


def looks_like_tarot_spread(text: str) -> bool:
    return parse_tarot_spread_ask(text) is not None


def normalize_seed(text: str) -> str:
    return " ".join((text or "").split()).strip()


def spread_question(
    *,
    ask_text: str,
    reply_text: str = "",
    reply_to_message_id: int | None = None,
) -> str:
    """The text a spread reads: the replied-to message for a reply, otherwise the ask."""
    if reply_to_message_id is not None:
        replied = normalize_seed(reply_text)
        if replied:
            return replied
    return normalize_seed(ask_text)


def spread_seed(
    *,
    chat_id: int,
    message_id: int | None,
    ask_text: str,
    reply_text: str = "",
    reply_to_message_id: int | None = None,
) -> str:
    """Key one deal to the asking message, so a repeated ask deals a new spread.

    Telegram message ids are unique per chat, so ``chat_id:message_id`` names one
    request. Without a message id (synthetic turns) only the question is hashed.
    """
    question = spread_question(
        ask_text=ask_text,
        reply_text=reply_text,
        reply_to_message_id=reply_to_message_id,
    )
    if message_id is None:
        return question
    return f"{chat_id}:{message_id}|{question}"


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
