"""Public PNG URLs for Mermaid diagrams (Telegraph Instant View).

Telegraph does not execute Mermaid, and ``telegra.ph/upload`` currently rejects
anonymous image posts. Instant View needs a publicly fetchable HTTPS ``img src``.
This adapter asks mermaid.ink first (white-background PNG), then Kroki, and
keeps a URL only after the host returns PNG bytes.
"""

from __future__ import annotations

import base64
import logging
import zlib
from typing import Protocol
from urllib.parse import urlencode

import aiohttp

from yuko.integrations.http_session import request_timeout_kwargs, session_scope

logger = logging.getLogger(__name__)

DEFAULT_MERMAID_INK_BASE = "https://mermaid.ink"
DEFAULT_KROKI_BASE = "https://kroki.io"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_MAX_PNG_BYTES = 5 * 1024 * 1024
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=15, connect=4, sock_read=12)
_USER_AGENT = "YukoCafeBot/1.0 (docs diagram images)"


class DiagramImageClientProtocol(Protocol):
    async def public_png_url(self, source: str) -> str | None: ...


def mermaid_ink_png_url(source: str, *, base: str = DEFAULT_MERMAID_INK_BASE) -> str:
    encoded = base64.urlsafe_b64encode(source.encode("utf-8")).decode("ascii")
    query = urlencode({"type": "png", "bgColor": "!white"})
    return f"{base.rstrip('/')}/img/{encoded}?{query}"


def kroki_png_url(source: str, *, base: str = DEFAULT_KROKI_BASE) -> str:
    compressed = zlib.compress(source.encode("utf-8"), 9)
    encoded = base64.urlsafe_b64encode(compressed).decode("ascii")
    return f"{base.rstrip('/')}/mermaid/png/{encoded}"


class MermaidImageClient:
    """Resolve a Mermaid source string to a verified public PNG URL."""

    def __init__(
        self,
        *,
        mermaid_ink_base: str = DEFAULT_MERMAID_INK_BASE,
        kroki_base: str = DEFAULT_KROKI_BASE,
        timeout: aiohttp.ClientTimeout | None = None,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._ink_base = (mermaid_ink_base or DEFAULT_MERMAID_INK_BASE).rstrip("/")
        self._kroki_base = (kroki_base or DEFAULT_KROKI_BASE).rstrip("/")
        self._timeout = timeout or _REQUEST_TIMEOUT
        self._session = session

    async def public_png_url(self, source: str) -> str | None:
        text = (source or "").strip()
        if not text:
            return None
        candidates = (
            mermaid_ink_png_url(text, base=self._ink_base),
            kroki_png_url(text, base=self._kroki_base),
        )
        for url in candidates:
            if await self._url_returns_png(url):
                return url
            logger.info("Diagram host did not return PNG: %s", url.split("?", 1)[0][:80])
        return None

    async def _url_returns_png(self, url: str) -> bool:
        try:
            async with session_scope(
                self._session,
                timeout=self._timeout,
                headers={"User-Agent": _USER_AGENT},
                session_cls=aiohttp.ClientSession,
            ) as session:
                async with session.get(
                    url,
                    **request_timeout_kwargs(self._session, self._timeout),
                ) as response:
                    if response.status != 200:
                        return False
                    payload = await response.content.read(_MAX_PNG_BYTES + 1)
        except Exception as exc:
            logger.warning("Diagram image fetch failed: %s", exc)
            return False
        if len(payload) > _MAX_PNG_BYTES:
            return False
        return payload.startswith(_PNG_MAGIC)
