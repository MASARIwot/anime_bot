"""MVS-Index read shapes. No I/O."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

StockKind = Literal["prices", "index", "digest"]
StockStatus = Literal["ok", "unavailable", "missed"]

DEMO_DISCLAIMER_EN = "Demo, not a buy signal."
DEMO_DISCLAIMER_UK = "Демо, не сигнал купувати."

_INDEX_WORDS = frozenset(
    {"index", "індекс", "індексу", "mvs-index", "mvs index"}
)
_DIGEST_WORDS = frozenset(
    {"digest", "дайджест", "дайджесту", "daily digest", "щоденний дайджест"}
)
_PRICE_WORDS = frozenset(
    {
        "prices",
        "price",
        "ціна",
        "ціни",
        "акції",
        "акція",
        "stock",
        "stocks",
        "ticker",
        "tickers",
    }
)
_INDEX_ASK_MARKERS = (
    "mvs-index",
    "mvs index",
    "індекс",
    "індексу",
)
_DIGEST_ASK_MARKERS = (
    "дайджест",
    "дайджесту",
    "digest",
)
_STOCK_ASK_MARKERS = (
    "акці",
    "stock",
    "stocks",
    "ticker",
    "tickers",
    "тікер",
)
_PRICE_ASK_MARKERS = (
    "ціна",
    "ціни",
    "ціну",
    "price",
    "prices",
)
_STEAM_ASK_MARKERS = ("steam", "стім", "стим")
_INDEX_WORD = re.compile(r"\bindex\b")
_TICKER_TOKEN = re.compile(r"\b(?:[A-Z]{2,5}(?:\.[A-Z])?|\d{4}\.T)\b")
_ASK_NOISE = re.compile(
    r"\b(?:юко|yuko|youko|яка|який|які|скільки|what(?:'s| is)?|the|of|for|"
    r"ціна|ціни|ціну|price|prices|please|будь ласка|зараз|now)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class BilingualText:
    uk: str
    en: str

    def for_language(self, language: str) -> str:
        if (language or "").strip().lower() == "en":
            return self.en or self.uk
        return self.uk or self.en


@dataclass(frozen=True, slots=True)
class StockSnapshot:
    """One Telegram-facing MVS-Index payload after parse."""

    kind: StockKind
    status: StockStatus
    as_of: str = ""
    session_date: str = ""
    currency: str | None = None
    stale: bool = False
    text: BilingualText = BilingualText(uk="", en="")
    disclaimer: str = DEMO_DISCLAIMER_EN
    symbol: str | None = None


def looks_like_stock(text: str) -> bool:
    """True for prices, a ticker, the MVS-Index, or the daily digest.

    Ordinary chat, including a line about Yuko herself, stays conversation.
    """
    raw = text or ""
    lower = " ".join(raw.lower().split())
    if not lower:
        return False
    if any(marker in lower for marker in _INDEX_ASK_MARKERS) or _INDEX_WORD.search(lower):
        return True
    if any(marker in lower for marker in _DIGEST_ASK_MARKERS):
        return True
    if any(marker in lower for marker in _STOCK_ASK_MARKERS):
        return True
    if _TICKER_TOKEN.search(raw):
        return True
    if not any(marker in lower for marker in _PRICE_ASK_MARKERS):
        return False
    if any(marker in lower for marker in _STEAM_ASK_MARKERS):
        return False
    leftover = _price_ask_leftover(raw)
    return leftover is not None


def _price_ask_leftover(text: str) -> str | None:
    cleaned = _ASK_NOISE.sub(" ", text or "")
    cleaned = re.sub(r"[?!.,:;\"'`]+", " ", cleaned)
    cleaned = " ".join(cleaned.split()).strip()
    if len(cleaned) < 2:
        return None
    return cleaned


def resolve_stock_ask(
    *,
    kind: str | None = None,
    symbol: str | None = None,
    query: str | None = None,
) -> tuple[StockKind, str | None]:
    """Map a tool or intent query to a public read: prices, index, or digest."""
    raw_kind = (kind or "").strip().lower()
    raw_symbol = (symbol or "").strip() or None
    raw_query = (query or "").strip()
    if raw_kind in {"index", "digest", "prices"}:
        chosen: StockKind = raw_kind  # type: ignore[assignment]
        if chosen != "prices":
            return chosen, None
        return "prices", _normalize_symbol(raw_symbol or _symbol_from_query(raw_query))
    needle = raw_query.lower()
    if needle in _INDEX_WORDS or "індекс" in needle or needle.endswith(" index"):
        return "index", None
    if needle in _DIGEST_WORDS or "дайджест" in needle or "digest" in needle:
        return "digest", None
    if raw_symbol:
        return "prices", _normalize_symbol(raw_symbol)
    if needle in _PRICE_WORDS or not needle:
        return "prices", None
    return "prices", _normalize_symbol(raw_query)


def parse_stock_payload(
    payload: Any,
    *,
    kind: StockKind,
    symbol: str | None = None,
) -> StockSnapshot:
    """Parse a public MVS-Index JSON object. A broken body is unavailable."""
    if not isinstance(payload, dict):
        return StockSnapshot(kind=kind, status="unavailable", symbol=symbol)
    text = _bilingual(payload.get("text"))
    if text is None:
        return StockSnapshot(kind=kind, status="unavailable", symbol=symbol)
    as_of = str(payload.get("as_of") or "").strip()
    session_date = str(payload.get("session_date") or "").strip()
    if not as_of or not session_date:
        return StockSnapshot(kind=kind, status="unavailable", symbol=symbol)
    currency = _currency(payload.get("currency"))
    stale = bool(payload.get("stale"))
    disclaimer = str(payload.get("disclaimer") or DEMO_DISCLAIMER_EN).strip() or DEMO_DISCLAIMER_EN
    status: StockStatus = "ok"
    if kind == "digest":
        digest_status = str(payload.get("status") or "").strip().lower()
        if digest_status and digest_status != "ready":
            status = "unavailable"
    return StockSnapshot(
        kind=kind,
        status=status,
        as_of=as_of,
        session_date=session_date,
        currency=currency,
        stale=stale,
        text=text,
        disclaimer=disclaimer,
        symbol=symbol,
    )


def _bilingual(value: Any) -> BilingualText | None:
    if not isinstance(value, dict):
        return None
    uk = str(value.get("uk") or "").strip()
    en = str(value.get("en") or "").strip()
    if not uk and not en:
        return None
    return BilingualText(uk=uk, en=en)


def _currency(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_symbol(value: str | None) -> str | None:
    text = (value or "").strip()
    return text.upper() if text else None


def _symbol_from_query(query: str) -> str | None:
    needle = query.strip()
    if not needle or needle.lower() in _PRICE_WORDS:
        return None
    return needle
