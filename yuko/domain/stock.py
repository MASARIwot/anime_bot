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
# Starter universe from the MVS-Index lookup. Unknown uppercase tokens stay chat.
KNOWN_STOCK_TICKERS = frozenset(
    {
        "7974.T",
        "6758.T",
        "7832.T",
        "9684.T",
        "4816.T",
        "9468.T",
        "9602.T",
        "NFLX",
        "DIS",
    }
)
_MVS_ASK = re.compile(r"\bmvs(?:-|\s+)index\b")
_INDEX_ASK = re.compile(
    r"\b(?:index|індекс|індексу|індексом|індексі|індекси)\b"
)
_DIGEST_ASK = re.compile(
    r"\b(?:digest|дайджест|дайджесту|дайджестом|дайджесті)\b"
)
_PRODUCT_DIGEST = re.compile(
    r"\b(?:щоденн\w*\s+дайджест\w*|daily digest|"
    r"дайджест\w*\s+дня|покаж\w*\s+дайджест\w*|"
    r"що в дайджест\w*\s+дня)\b"
)
_NEWS_DIGEST = re.compile(r"\b(?:новин\w*|news|steam|стім|стим|аніме|anime)\b")
_STOCK_SHARE_ASK = re.compile(
    r"\b(?:stocks?|акці(?:я|ї|ю|єю|ях|ям|ями|й)|tickers?|тікер(?:а|у|ом|і|и|ів)?)\b"
)
_PRICE_ASK = re.compile(
    r"\b(?:prices?|ціна|ціни|ціну|ціною|ціні)\b"
)
_PRICE_QUOTE_ASK = re.compile(
    r"\b(?:prices?|ціна|ціни|ціну|ціні)\b"
)
_COST_IDIOM = re.compile(
    r"\bбудь-як\w*\s+ціною\b|\bдорог\w*\s+ціною\b|\bціною\s+житт"
)
_LATIN_NAME = re.compile(r"[A-Za-z]{2,}")
_STEAM_ASK = re.compile(r"\b(?:steam|стім|стим)\b")
_IN_STOCK = re.compile(r"\b(?:in|out of)\s+stocks?\b")
_DOLLAR_TICKER = re.compile(
    r"\$([A-Za-z]{1,5}(?:\.[A-Za-z])?|\d{4}\.[Tt])(?![A-Za-z0-9]|\.[A-Za-z])"
)
_JP_TICKER = re.compile(r"\b\d{4}\.[Tt]\b")
_TICKER_TOKEN = re.compile(
    r"(?<![A-Za-z0-9])\$?\(?([A-Za-z]{2,5}(?:\.[A-Za-z])?|\d{4}\.[Tt])\)?(?![A-Za-z0-9]|\.[A-Za-z])"
)
# DIS collides with ordinary English `dis`; other starter tickers stay distinctive.
_CASE_SENSITIVE_TICKERS = frozenset({"DIS"})
_ASK_NOISE = re.compile(
    r"\b(?:юко|yuko|youko|яка|який|які|якою|скільки|what(?:'s| is)?|the|of|for|"
    r"ціна|ціни|ціну|ціною|ціні|price|prices|please|будь ласка|зараз|now|"
    r"дайджест|дайджесту|digest|stock|stocks)\b",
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
    if _MVS_ASK.search(lower) or _INDEX_ASK.search(lower):
        return True
    if _STOCK_SHARE_ASK.search(lower) and not _availability_only(lower):
        return True
    if _dollar_ticker_ask(raw) or _known_ticker_ask(raw):
        return True
    if _DIGEST_ASK.search(lower) and _digest_is_stock_ask(lower):
        return True
    if _COST_IDIOM.search(lower):
        return False
    if not _PRICE_ASK.search(lower):
        return False
    if _STEAM_ASK.search(lower):
        return False
    if _PRICE_QUOTE_ASK.search(lower):
        return True
    leftover = _price_ask_leftover(raw)
    return leftover is not None and bool(
        _LATIN_NAME.search(leftover) or _known_ticker_ask(raw)
    )


def _availability_only(lower: str) -> bool:
    """True when the only stock word is inventory talk such as «in stock»."""
    if not _IN_STOCK.search(lower):
        return False
    stripped = _IN_STOCK.sub(" ", lower)
    return _STOCK_SHARE_ASK.search(stripped) is None


def _digest_is_stock_ask(lower: str) -> bool:
    stockish = bool(
        _STOCK_SHARE_ASK.search(lower) or _MVS_ASK.search(lower) or _INDEX_ASK.search(lower)
    )
    if stockish:
        return True
    if _NEWS_DIGEST.search(lower):
        return False
    return bool(_PRODUCT_DIGEST.search(lower))


def _dollar_ticker_ask(text: str) -> bool:
    for match in _DOLLAR_TICKER.finditer(text or ""):
        if match.group(1).upper() in KNOWN_STOCK_TICKERS:
            return True
    return False


def _known_ticker_ask(text: str) -> bool:
    for match in _TICKER_TOKEN.finditer(text or ""):
        token = match.group(1)
        upper = token.upper()
        if upper not in KNOWN_STOCK_TICKERS:
            continue
        if upper in _CASE_SENSITIVE_TICKERS and token != upper:
            continue
        return True
    jp = _JP_TICKER.search(text or "")
    return bool(jp and jp.group(0).upper() in KNOWN_STOCK_TICKERS)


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
