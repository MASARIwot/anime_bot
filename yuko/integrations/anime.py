"""Jikan anime lookup. No Telegram types."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from typing import Any, Protocol

import aiohttp

logger = logging.getLogger(__name__)

JIKAN_BASE = "https://api.jikan.moe/v4"
_MAX_ATTEMPTS = 3
_RETRY_DELAY_SECONDS = 1.5
_AIRING_CACHE_TTL_SECONDS = 600


class AnimeLookup(Protocol):
    async def search(self, query: str) -> dict[str, Any] | None: ...

    async def currently_airing(self, limit: int = 8) -> list[dict[str, Any]]: ...

    async def search_many(self, query: str, limit: int = 5) -> list[dict[str, Any]]: ...


def _extract_trailer_url(trailer: dict | None) -> str | None:
    if not trailer:
        return None
    if trailer.get("url"):
        return trailer["url"]
    if trailer.get("youtube_id"):
        return f"https://www.youtube.com/watch?v={trailer['youtube_id']}"
    embed_url = trailer.get("embed_url") or ""
    match = re.search(r"/embed/([\w-]+)", embed_url)
    if match:
        return f"https://www.youtube.com/watch?v={match.group(1)}"
    return None


def _show_from_payload(item: dict[str, Any], *, synopsis_limit: int) -> dict[str, Any]:
    images = item.get("images", {})
    image_url = images.get("jpg", {}).get("large_image_url") or images.get("jpg", {}).get("image_url")
    synopsis = item.get("synopsis") or ""
    if len(synopsis) > synopsis_limit:
        synopsis = synopsis[:synopsis_limit] + "..."
    return {
        "mal_id": item.get("mal_id"),
        "title": item.get("title") or "",
        "score": item.get("score", "N/A"),
        "status": item.get("status", ""),
        "synopsis": synopsis,
        "url": item.get("url", ""),
        "image_url": image_url,
        "trailer_url": _extract_trailer_url(item.get("trailer")),
    }


class JikanClient:
    def __init__(self) -> None:
        self._airing: list[dict[str, Any]] | None = None
        self._fetched_at: datetime | None = None

    async def _get_json(self, url: str, label: str) -> dict | None:
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                async with aiohttp.ClientSession(skip_auto_headers=["Accept-Encoding"]) as session:
                    async with session.get(url) as response:
                        data = await response.json(content_type=None)
                        if response.status == 200:
                            return data
                        if response.status >= 500 and attempt < _MAX_ATTEMPTS:
                            await asyncio.sleep(_RETRY_DELAY_SECONDS)
                            continue
                        logger.warning("Jikan %s returned %s", label, response.status)
                        return None
            except Exception as exc:
                if attempt < _MAX_ATTEMPTS:
                    logger.info("Jikan %s error on attempt %s: %s", label, attempt, type(exc).__name__)
                    await asyncio.sleep(_RETRY_DELAY_SECONDS)
                    continue
                logger.warning("Jikan %s failed: %s", label, type(exc).__name__)
                return None
        return None

    async def currently_airing(self, limit: int = 8) -> list[dict[str, Any]]:
        now = datetime.now()
        if (
            self._airing is not None
            and self._fetched_at is not None
            and now - self._fetched_at < timedelta(seconds=_AIRING_CACHE_TTL_SECONDS)
        ):
            return self._airing[:limit]
        data = await self._get_json(f"{JIKAN_BASE}/seasons/now", "seasons/now")
        if data is None:
            return self._airing[:limit] if self._airing else []
        shows = [_show_from_payload(item, synopsis_limit=120) for item in data.get("data", [])]
        self._airing = shows
        self._fetched_at = now
        return shows[:limit]

    def _cached_by_title(self, query: str) -> dict[str, Any] | None:
        if not self._airing:
            return None
        needle = query.strip().lower()
        if not needle:
            return None
        for show in self._airing:
            title = str(show.get("title") or "").lower()
            if needle in title or title in needle:
                return {
                    **show,
                    "status": show.get("status") or "Currently Airing",
                }
        return None

    async def search(self, query: str) -> dict[str, Any] | None:
        cached = self._cached_by_title(query)
        if cached:
            return cached
        data = await self._get_json(f"{JIKAN_BASE}/anime?q={query}&limit=1", "search")
        if data is None:
            return None
        results = data.get("data") or []
        if not results:
            return None
        return _show_from_payload(results[0], synopsis_limit=200)

    async def search_many(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        needle = (query or "").strip()
        if not needle:
            return []
        data = await self._get_json(
            f"{JIKAN_BASE}/anime?q={needle}&limit={max(1, min(limit, 8))}",
            "search_many",
        )
        if data is None:
            found = await self.search(needle)
            return [found] if found else []
        return [_show_from_payload(item, synopsis_limit=120) for item in (data.get("data") or [])[:limit]]
