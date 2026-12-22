"""Anime lookup clients. No Telegram types.

Jikan is the primary MAL-shaped source. Pair it with AniList (or another
AnimeLookup) via FallbackAnimeLookup when egress to api.jikan.moe fails.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, Protocol

import aiohttp

from yuko.integrations.http_session import request_timeout_kwargs, session_scope

logger = logging.getLogger(__name__)

JIKAN_BASE = "https://api.jikan.moe/v4"
# Fail fast: never hold a turn for minutes waiting on Jikan.
_MAX_ATTEMPTS = 2
_RETRY_DELAY_SECONDS = 0.35
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=6, connect=2.5, sock_read=4)
_AIRING_CACHE_TTL_SECONDS = 600
_SEARCH_CACHE_TTL_SECONDS = 900


class AnimeLookup(Protocol):
    async def search(self, query: str) -> dict[str, Any] | None: ...

    async def currently_airing(self, limit: int = 8) -> list[dict[str, Any]]: ...

    async def search_many(self, query: str, limit: int = 5) -> list[dict[str, Any]]: ...


class FallbackAnimeLookup:
    """Try providers in order; move on when a call returns None / empty / raises.

    Keeps the same show dict shape so turn/picker/poster code stays provider-agnostic.
    """

    def __init__(self, providers: Sequence[AnimeLookup]) -> None:
        if not providers:
            raise ValueError("FallbackAnimeLookup needs at least one provider")
        self._providers = list(providers)

    @property
    def providers(self) -> tuple[AnimeLookup, ...]:
        return tuple(self._providers)

    async def search(self, query: str) -> dict[str, Any] | None:
        for provider in self._providers:
            try:
                hit = await provider.search(query)
            except Exception as exc:
                logger.info(
                    "Anime search fallback: %s failed (%s)",
                    type(provider).__name__,
                    type(exc).__name__,
                )
                continue
            if hit:
                return hit
        return None

    async def currently_airing(self, limit: int = 8) -> list[dict[str, Any]]:
        for provider in self._providers:
            try:
                shows = await provider.currently_airing(limit=limit)
            except Exception as exc:
                logger.info(
                    "Anime airing fallback: %s failed (%s)",
                    type(provider).__name__,
                    type(exc).__name__,
                )
                continue
            if shows:
                return shows
        return []

    async def search_many(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        for provider in self._providers:
            try:
                shows = await provider.search_many(query, limit=limit)
            except Exception as exc:
                logger.info(
                    "Anime search_many fallback: %s failed (%s)",
                    type(provider).__name__,
                    type(exc).__name__,
                )
                continue
            if shows:
                return shows
        return []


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
    jpg = images.get("jpg") or {}
    webp = images.get("webp") or {}
    image_url = (
        jpg.get("large_image_url")
        or jpg.get("image_url")
        or webp.get("large_image_url")
        or webp.get("image_url")
    )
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
        "source": "jikan",
    }


class JikanClient:
    def __init__(
        self,
        *,
        timeout: aiohttp.ClientTimeout | None = None,
        max_attempts: int = _MAX_ATTEMPTS,
        retry_delay: float = _RETRY_DELAY_SECONDS,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._timeout = timeout or _REQUEST_TIMEOUT
        self._max_attempts = max(1, max_attempts)
        self._retry_delay = max(0.0, retry_delay)
        self._session = session
        self._airing: list[dict[str, Any]] | None = None
        self._fetched_at: datetime | None = None
        self._search_cache: dict[str, tuple[datetime, dict[str, Any]]] = {}

    async def _get_json(self, url: str, label: str) -> dict | None:
        for attempt in range(1, self._max_attempts + 1):
            try:
                async with session_scope(
                    self._session,
                    timeout=self._timeout,
                    session_cls=aiohttp.ClientSession,
                ) as session:
                    async with session.get(url, **request_timeout_kwargs(self._session, self._timeout)) as response:
                        data = await response.json(content_type=None)
                        if response.status == 200:
                            return data
                        if response.status >= 500 and attempt < self._max_attempts:
                            await asyncio.sleep(self._retry_delay)
                            continue
                        logger.warning("Jikan %s returned %s", label, response.status)
                        return None
            except Exception as exc:
                if attempt < self._max_attempts:
                    logger.info("Jikan %s error on attempt %s: %s", label, attempt, type(exc).__name__)
                    await asyncio.sleep(self._retry_delay)
                    continue
                logger.warning("Jikan %s failed: %s", label, type(exc).__name__)
                return None
        return None

    def _remember_search(self, query: str, show: dict[str, Any]) -> None:
        key = query.strip().lower()
        if not key:
            return
        self._search_cache[key] = (datetime.now(), show)
        title = str(show.get("title") or "").strip().lower()
        if title and title != key:
            self._search_cache[title] = (datetime.now(), show)

    def _cached_search(self, query: str) -> dict[str, Any] | None:
        key = query.strip().lower()
        if not key:
            return None
        hit = self._search_cache.get(key)
        if hit is None:
            return None
        fetched_at, show = hit
        if datetime.now() - fetched_at > timedelta(seconds=_SEARCH_CACHE_TTL_SECONDS):
            self._search_cache.pop(key, None)
            return None
        return dict(show)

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
            # Prefer stale cache over blocking the turn again.
            return self._airing[:limit] if self._airing else []
        shows = [_show_from_payload(item, synopsis_limit=120) for item in data.get("data", [])]
        self._airing = shows
        self._fetched_at = now
        for show in shows:
            title = str(show.get("title") or "")
            if title:
                self._remember_search(title, show)
        return shows[:limit]

    def _cached_by_title(self, query: str) -> dict[str, Any] | None:
        cached = self._cached_search(query)
        if cached:
            return cached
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
        show = _show_from_payload(results[0], synopsis_limit=200)
        self._remember_search(query, show)
        return show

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
        shows = [_show_from_payload(item, synopsis_limit=120) for item in (data.get("data") or [])[:limit]]
        for show in shows:
            self._remember_search(str(show.get("title") or needle), show)
        return shows
