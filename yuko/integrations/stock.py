"""Read-only MVS-Index client for the public `/api/v1` routes.

Yuko GETs stored prices, the index, and the daily digest. She does not open
the stock database and does not start collection. A timeout or a silent host
is unavailable, not a guessed price.
"""

from __future__ import annotations

import logging
from typing import Any, Protocol
from urllib.parse import urlencode

import aiohttp

from yuko.domain.stock import StockKind, StockSnapshot, parse_stock_payload
from yuko.integrations.http_session import request_timeout_kwargs, session_scope

logger = logging.getLogger(__name__)

DEFAULT_STOCK_API_URL = "http://api:8000"
_USER_AGENT = "YukoCafeBot/1.0 (MVS-Index read)"
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=4, connect=1.5, sock_read=2.5)
_MAX_ATTEMPTS = 2
_RETRY_DELAY_SECONDS = 0.2


class StockReader(Protocol):
    """Public MVS-Index GET client. Tests inject a fake."""

    async def prices(self, symbol: str | None = None) -> StockSnapshot: ...

    async def index(self) -> StockSnapshot: ...

    async def digest(self) -> StockSnapshot: ...


class StockApiClient:
    """GET `/api/v1/prices`, `/api/v1/index`, and `/api/v1/digest`."""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_STOCK_API_URL,
        timeout: aiohttp.ClientTimeout | None = None,
        max_attempts: int = _MAX_ATTEMPTS,
        retry_delay: float = _RETRY_DELAY_SECONDS,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._base = (base_url or DEFAULT_STOCK_API_URL).rstrip("/")
        self._timeout = timeout or _REQUEST_TIMEOUT
        self._max_attempts = max(1, max_attempts)
        self._retry_delay = max(0.0, retry_delay)
        self._session = session

    async def prices(self, symbol: str | None = None) -> StockSnapshot:
        needle = (symbol or "").strip() or None
        path = "/api/v1/prices"
        if needle:
            path = f"{path}?{urlencode({'symbol': needle})}"
        payload, status = await self._get_json(path, "prices")
        if status == 404:
            return StockSnapshot(kind="prices", status="missed", symbol=needle)
        if payload is None:
            return StockSnapshot(kind="prices", status="unavailable", symbol=needle)
        return parse_stock_payload(payload, kind="prices", symbol=needle)

    async def index(self) -> StockSnapshot:
        payload, status = await self._get_json("/api/v1/index", "index")
        if payload is None or status != 200:
            return StockSnapshot(kind="index", status="unavailable")
        return parse_stock_payload(payload, kind="index")

    async def digest(self) -> StockSnapshot:
        payload, status = await self._get_json("/api/v1/digest", "digest")
        if payload is None or status != 200:
            return StockSnapshot(kind="digest", status="unavailable")
        return parse_stock_payload(payload, kind="digest")

    async def read(
        self,
        kind: StockKind,
        *,
        symbol: str | None = None,
    ) -> StockSnapshot:
        if kind == "index":
            return await self.index()
        if kind == "digest":
            return await self.digest()
        return await self.prices(symbol)

    async def _get_json(self, path: str, label: str) -> tuple[Any | None, int | None]:
        url = f"{self._base}{path}"
        headers = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
        for attempt in range(1, self._max_attempts + 1):
            try:
                async with session_scope(
                    self._session,
                    timeout=self._timeout,
                    headers=headers,
                    session_cls=aiohttp.ClientSession,
                ) as session:
                    async with session.get(
                        url,
                        headers=headers,
                        **request_timeout_kwargs(self._session, self._timeout),
                    ) as response:
                        if response.status == 404:
                            return None, 404
                        try:
                            data = await response.json(content_type=None)
                        except Exception:
                            data = None
                        if response.status == 200:
                            return data, 200
                        if response.status >= 500 and attempt < self._max_attempts:
                            await _sleep(self._retry_delay)
                            continue
                        logger.warning("MVS-Index %s returned %s", label, response.status)
                        return None, response.status
            except Exception as exc:
                if attempt < self._max_attempts:
                    logger.info(
                        "MVS-Index %s error on attempt %s: %s",
                        label,
                        attempt,
                        type(exc).__name__,
                    )
                    await _sleep(self._retry_delay)
                    continue
                logger.warning("MVS-Index %s failed: %s", label, type(exc).__name__)
                return None, None
        return None, None


async def _sleep(seconds: float) -> None:
    if seconds <= 0:
        return
    import asyncio

    await asyncio.sleep(seconds)
