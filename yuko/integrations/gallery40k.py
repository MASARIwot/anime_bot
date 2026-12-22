"""Primarch / 40k character art via 40k.gallery public WordPress media.

Wahapedia datasheets have no portraits. Fandom pageimages exist but the static
CDN is Cloudflare-blocked from this egress and from Telegram ``sendPhoto``.
``40k.gallery`` exposes ``/wp-json/wp/v2/media`` and serves JPEGs on
``artwork.40k.gallery`` that we can fetch and Telegram can attach.

A miss stays a miss — never invent art. Prefer an exact or near-exact title
match for the datasheet name.
"""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import quote_plus

import aiohttp

from yuko.integrations.http_session import request_timeout_kwargs, session_scope
from yuko.integrations.warhammer40k import fold_catalog_name

logger = logging.getLogger(__name__)

DEFAULT_GALLERY_API = "https://40k.gallery/wp-json/wp/v2"
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=8, connect=3, sock_read=6)
_HEADERS = {
    "User-Agent": "YukoCatalog/1.0 (catalog browse; +https://40k.gallery)",
    "Accept": "application/json",
}
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _clean_title(value: str) -> str:
    text = _HTML_TAG_RE.sub(" ", value or "")
    text = text.replace("&#8217;", "'").replace("&amp;", "&").replace("&quot;", '"')
    return " ".join(text.split()).strip()


class Gallery40kImageClient:
    """Resolve an attachable artwork URL for a Warhammer character name."""

    def __init__(
        self,
        *,
        api_base: str = DEFAULT_GALLERY_API,
        timeout: aiohttp.ClientTimeout | None = None,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._api = (api_base or DEFAULT_GALLERY_API).rstrip("/")
        self._timeout = timeout or _REQUEST_TIMEOUT
        self._session = session
        self._cache: dict[str, str | None] = {}

    async def image_url(self, name: str) -> str | None:
        needle = (name or "").strip()
        if not needle:
            return None
        cache_key = fold_catalog_name(needle)
        if cache_key in self._cache:
            return self._cache[cache_key]

        query = self._search_query(needle)
        rows = await self._search_media(query)
        if not rows and query != needle:
            rows = await self._search_media(needle)
        url = self._pick_url(needle, rows)
        # artwork.40k.gallery JPEGs from the media API are the attachable host we
        # verified for Telegram; other hosts still need a fetchability check.
        if url and "artwork.40k.gallery/" not in url and not await self._url_attachable(url):
            url = None
        self._cache[cache_key] = url
        return url

    def _search_query(self, name: str) -> str:
        # Prefer the distinctive last token for compound names (Roboute Guilliman).
        parts = [part for part in re.split(r"[\s\-]+", name.strip()) if part]
        if len(parts) >= 2 and fold_catalog_name(parts[0]) in {"roboute", "lion", "magnus"}:
            if fold_catalog_name(parts[0]) == "lion":
                return "Lion El Jonson"
            if fold_catalog_name(parts[0]) == "magnus":
                return "Magnus the Red"
            return parts[-1]
        return name

    async def _search_media(self, query: str) -> list[dict[str, Any]]:
        endpoint = f"{self._api}/media?search={quote_plus(query)}&per_page=10"
        try:
            async with session_scope(
                self._session,
                timeout=self._timeout,
                headers=_HEADERS,
                session_cls=aiohttp.ClientSession,
            ) as session:
                async with session.get(
                    endpoint,
                    headers=_HEADERS,
                    **request_timeout_kwargs(self._session, self._timeout),
                ) as response:
                    if response.status != 200:
                        logger.info("40k.gallery media status %s", response.status)
                        return []
                    payload: Any = await response.json(content_type=None)
        except Exception as exc:
            logger.info("40k.gallery media failed: %s", type(exc).__name__)
            return []
        if not isinstance(payload, list):
            return []
        return [row for row in payload if isinstance(row, dict)]

    def _pick_url(self, name: str, rows: list[dict[str, Any]]) -> str | None:
        folded = fold_catalog_name(name)
        compact = re.sub(r"[^a-z0-9]+", "", folded)
        tokens = [part for part in folded.split() if part]
        scored: list[tuple[int, int, str]] = []
        for row in rows:
            title = _clean_title(str((row.get("title") or {}).get("rendered") or row.get("title") or ""))
            source = str(row.get("source_url") or "").strip()
            if not source.startswith("http"):
                continue
            title_fold = fold_catalog_name(title)
            title_compact = re.sub(r"[^a-z0-9]+", "", title_fold)
            score = 0
            if title_fold == folded or title_compact == compact:
                score = 100
            elif folded and folded in title_fold:
                score = 80
            elif tokens and all(token in title_fold for token in tokens[-1:]):
                # Last distinctive token (Guilliman, Angron, …).
                score = 60
                if len(tokens) > 1 and tokens[0] in title_fold:
                    score = 70
            if score:
                scored.append((score, len(title_fold), source))
        if not scored:
            return None
        # Prefer exact / high scores, then shorter titles (solo portrait over "vs" scenes).
        scored.sort(key=lambda item: (-item[0], item[1]))
        return scored[0][2]

    async def _url_attachable(self, url: str) -> bool:
        headers = {"User-Agent": _HEADERS["User-Agent"]}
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
                    if response.status != 200:
                        return False
                    ctype = (response.content_type or "").lower()
                    if ctype and not ctype.startswith("image/") and "octet-stream" not in ctype:
                        return False
                    chunk = await response.content.read(64)
                    return bool(chunk)
        except Exception:
            return False
