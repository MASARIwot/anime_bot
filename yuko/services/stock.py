"""MVS-Index tool: prices, index, and the stored digest. Never invents figures."""

from __future__ import annotations

from typing import Protocol

from yuko.domain.stock import (
    DEMO_DISCLAIMER_EN,
    DEMO_DISCLAIMER_UK,
    StockKind,
    StockSnapshot,
    looks_like_stock,
    resolve_stock_ask,
)
from yuko.integrations.stock import StockReader


class StockCaller(Protocol):
    """Turn-time tool. Silent API stays an honest unavailable line."""

    async def call(
        self,
        *,
        kind: str | None = None,
        symbol: str | None = None,
        query: str | None = None,
    ) -> StockSnapshot: ...

    async def as_text(
        self,
        *,
        kind: str | None = None,
        symbol: str | None = None,
        query: str | None = None,
        language: str = "uk",
    ) -> str: ...


class StockTool:
    """Fetch one public MVS-Index read and format model context."""

    def __init__(self, client: StockReader) -> None:
        self._client = client

    async def call(
        self,
        *,
        kind: str | None = None,
        symbol: str | None = None,
        query: str | None = None,
    ) -> StockSnapshot:
        chosen, ticker = resolve_stock_ask(kind=kind, symbol=symbol, query=query)
        if chosen == "index":
            return await self._client.index()
        if chosen == "digest":
            return await self._client.digest()
        return await self._client.prices(ticker)

    async def as_text(
        self,
        *,
        kind: str | None = None,
        symbol: str | None = None,
        query: str | None = None,
        language: str = "uk",
    ) -> str:
        snapshot = await self.call(kind=kind, symbol=symbol, query=query)
        return format_stock_context(snapshot, language=language)


def reply_may_fetch_stock(text: str) -> bool:
    """The reply model may fetch MVS-Index only for a prices, ticker, index, or digest ask.

    Ordinary chat, including a line about Yuko herself, stays conversation.
    """
    return looks_like_stock(text)


def format_stock_context(snapshot: StockSnapshot, *, language: str) -> str:
    """Honest model context. Show stale, mixed currency, and the demo label."""
    english = (language or "").strip().lower() == "en"
    if snapshot.status == "unavailable":
        return _unavailable(language=language)
    if snapshot.status == "missed":
        return _missed(snapshot.symbol, language=language)
    body = snapshot.text.for_language(language)
    currency = _currency_label(snapshot.currency, english=english)
    stale = "true" if snapshot.stale else "false"
    disclaimer = DEMO_DISCLAIMER_EN if english else DEMO_DISCLAIMER_UK
    if english:
        lines = [
            f"[MVS-Index {snapshot.kind}]",
            f"as_of: {snapshot.as_of}",
            f"session_date: {snapshot.session_date}",
            f"currency: {currency}",
            f"stale: {stale}",
        ]
        if snapshot.stale:
            lines.append(
                "This read is stale: a last close was carried forward or a dated FX rate is stale."
            )
        if snapshot.symbol:
            lines.append(f"symbol: {snapshot.symbol}")
        lines.append(body)
        lines.append(f"{disclaimer} This is not financial advice.")
        lines.append("Use only these stored facts. Do not invent prices or treat this as a buy signal.")
        return "\n".join(lines)
    lines = [
        f"[MVS-Index {snapshot.kind}]",
        f"as_of: {snapshot.as_of}",
        f"session_date: {snapshot.session_date}",
        f"currency: {currency}",
        f"stale: {stale}",
    ]
    if snapshot.stale:
        lines.append(
            "Цей зріз застарілий: останнє закриття взято з попередньої сесії або курс застарів."
        )
    if snapshot.symbol:
        lines.append(f"symbol: {snapshot.symbol}")
    lines.append(body)
    lines.append(f"{disclaimer}. Це не фінансова порада.")
    lines.append("Бери лише ці збережені факти. Не вигадуй ціни і не подавай це як сигнал купувати.")
    return "\n".join(lines)


def _unavailable(*, language: str) -> str:
    if (language or "").strip().lower() == "en":
        return (
            "[MVS-Index data is unavailable. "
            "Say briefly that the data is unavailable. Do not invent prices.]"
        )
    return (
        "[Дані MVS-Index зараз недоступні. "
        "Коротко скажи, що дані недоступні. Не вигадуй ціни.]"
    )


def _missed(symbol: str | None, *, language: str) -> str:
    subject = symbol or "?"
    if (language or "").strip().lower() == "en":
        return (
            f"[MVS-Index has no stored price for {subject!r}. "
            "Say you could not find that ticker. Do not invent a price.]"
        )
    return (
        f"[У MVS-Index немає збереженої ціни для {subject!r}. "
        "Скажи, що такого тікера не знайшла. Не вигадуй ціну.]"
    )


def _currency_label(currency: str | None, *, english: bool) -> str:
    if currency:
        return currency
    if english:
        return "mixed (envelope currency is null)"
    return "змішана (валюта конверта null)"
