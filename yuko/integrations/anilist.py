"""AniList GraphQL public anime lookup. No auth. Same show shape as JikanClient."""

from __future__ import annotations

import asyncio
import html
import logging
import re
from datetime import datetime, timedelta
from typing import Any

import aiohttp

from yuko.integrations.http_session import request_timeout_kwargs, session_scope

logger = logging.getLogger(__name__)

DEFAULT_ANILIST_URL = "https://graphql.anilist.co"
_MAX_ATTEMPTS = 2
_RETRY_DELAY_SECONDS = 0.35
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=6, connect=2.5, sock_read=4)
_AIRING_CACHE_TTL_SECONDS = 600
_SEARCH_CACHE_TTL_SECONDS = 900

_STATUS_MAP = {
    "FINISHED": "Finished Airing",
    "RELEASING": "Currently Airing",
    "NOT_YET_RELEASED": "Not yet aired",
    "CANCELLED": "Cancelled",
    "HIATUS": "Hiatus",
}

_SEARCH_QUERY = """
query ($q: String, $limit: Int) {
  Page(perPage: $limit) {
    media(search: $q, type: ANIME, sort: SEARCH_MATCH) {
      id
      idMal
      title { romaji english native }
      averageScore
      status
      description(asHtml: false)
      siteUrl
      coverImage { large medium }
      trailer { id site }
    }
  }
}
"""

_AIRING_QUERY = """
query ($limit: Int) {
  Page(perPage: $limit) {
    media(type: ANIME, status: RELEASING, sort: POPULARITY_DESC) {
      id
      idMal
      title { romaji english native }
      averageScore
      status
      description(asHtml: false)
      siteUrl
      coverImage { large medium }
      trailer { id site }
    }
  }
}
"""


def _strip_html(text: str) -> str:
    value = re.sub(r"<br\s*/?>", "\n", text or "", flags=re.IGNORECASE)
    value = re.sub(r"<[^>]+>", "", value)
    return html.unescape(value).strip()


def _trailer_url(trailer: dict | None) -> str | None:
    if not trailer:
        return None
    site = str(trailer.get("site") or "").lower()
    trailer_id = trailer.get("id")
    if not trailer_id:
        return None
    if site == "youtube":
        return f"https://www.youtube.com/watch?v={trailer_id}"
    if site == "dailymotion":
        return f"https://www.dailymotion.com/video/{trailer_id}"
    return None


def _score(value: Any) -> Any:
    if value is None:
        return "N/A"
    try:
        # AniList uses 0–100; keep one decimal on the 0–10 scale Jikan uses.
        return round(float(value) / 10.0, 1)
    except (TypeError, ValueError):
        return "N/A"


def show_from_anilist(item: dict[str, Any], *, synopsis_limit: int) -> dict[str, Any]:
    titles = item.get("title") or {}
    title = (
        titles.get("romaji")
        or titles.get("english")
        or titles.get("native")
        or ""
    )
    cover = item.get("coverImage") or {}
    image_url = cover.get("large") or cover.get("medium")
    synopsis = _strip_html(str(item.get("description") or ""))
    if len(synopsis) > synopsis_limit:
        synopsis = synopsis[:synopsis_limit].rstrip() + "..."
    mal_id = item.get("idMal")
    if mal_id is None:
        mal_id = item.get("id")
    status = _STATUS_MAP.get(str(item.get("status") or ""), str(item.get("status") or ""))
    return {
        "mal_id": mal_id,
        "anilist_id": item.get("id"),
        "title": title,
        "score": _score(item.get("averageScore")),
        "status": status,
        "synopsis": synopsis,
        "url": item.get("siteUrl") or "",
        "image_url": image_url,
        "trailer_url": _trailer_url(item.get("trailer")),
        "source": "anilist",
    }


class AniListClient:
    """Public AniList GraphQL client implementing the AnimeLookup shape."""

    def __init__(
        self,
        *,
        endpoint: str = DEFAULT_ANILIST_URL,
        timeout: aiohttp.ClientTimeout | None = None,
        max_attempts: int = _MAX_ATTEMPTS,
        retry_delay: float = _RETRY_DELAY_SECONDS,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._endpoint = (endpoint or DEFAULT_ANILIST_URL).rstrip("/")
        self._timeout = timeout or _REQUEST_TIMEOUT
        self._max_attempts = max(1, max_attempts)
        self._retry_delay = max(0.0, retry_delay)
        self._session = session
        self._airing: list[dict[str, Any]] | None = None
        self._fetched_at: datetime | None = None
        self._search_cache: dict[str, tuple[datetime, dict[str, Any]]] = {}

    async def currently_airing(self, limit: int = 8) -> list[dict[str, Any]]:
        now = datetime.now()
        if (
            self._airing is not None
            and self._fetched_at is not None
            and now - self._fetched_at < timedelta(seconds=_AIRING_CACHE_TTL_SECONDS)
        ):
            return self._airing[:limit]
        data = await self._graphql(_AIRING_QUERY, {"limit": max(1, min(limit, 20))}, "airing")
        if data is None:
            return self._airing[:limit] if self._airing else []
        media = (((data.get("data") or {}).get("Page") or {}).get("media")) or []
        shows = [show_from_anilist(item, synopsis_limit=120) for item in media]
        self._airing = shows
        self._fetched_at = now
        for show in shows:
            title = str(show.get("title") or "")
            if title:
                self._remember_search(title, show)
        return shows[:limit]

    async def search(self, query: str) -> dict[str, Any] | None:
        cached = self._cached_search(query)
        if cached:
            return cached
        needle = (query or "").strip()
        if not needle:
            return None
        data = await self._graphql(_SEARCH_QUERY, {"q": needle, "limit": 1}, "search")
        if data is None:
            return None
        media = (((data.get("data") or {}).get("Page") or {}).get("media")) or []
        if not media:
            return None
        show = show_from_anilist(media[0], synopsis_limit=200)
        self._remember_search(needle, show)
        return show

    async def search_many(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        needle = (query or "").strip()
        if not needle:
            return []
        data = await self._graphql(
            _SEARCH_QUERY,
            {"q": needle, "limit": max(1, min(limit, 8))},
            "search_many",
        )
        if data is None:
            found = await self.search(needle)
            return [found] if found else []
        media = (((data.get("data") or {}).get("Page") or {}).get("media")) or []
        shows = [show_from_anilist(item, synopsis_limit=120) for item in media[:limit]]
        for show in shows:
            self._remember_search(str(show.get("title") or needle), show)
        return shows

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

    async def _graphql(self, query: str, variables: dict[str, Any], label: str) -> dict | None:
        payload = {"query": query, "variables": variables}
        for attempt in range(1, self._max_attempts + 1):
            try:
                async with session_scope(
                    self._session,
                    timeout=self._timeout,
                    session_cls=aiohttp.ClientSession,
                ) as session:
                    async with session.post(self._endpoint, json=payload, **request_timeout_kwargs(self._session, self._timeout)) as response:
                        try:
                            data = await response.json(content_type=None)
                        except Exception:
                            data = None
                        if response.status == 200 and isinstance(data, dict) and "errors" not in data:
                            return data
                        if response.status == 200 and isinstance(data, dict) and data.get("data"):
                            # Partial success with errors — still usable if media present.
                            return data
                        if response.status >= 500 and attempt < self._max_attempts:
                            await asyncio.sleep(self._retry_delay)
                            continue
                        logger.warning("AniList %s returned %s", label, response.status)
                        return None
            except Exception as exc:
                if attempt < self._max_attempts:
                    logger.info(
                        "AniList %s error on attempt %s: %s",
                        label,
                        attempt,
                        type(exc).__name__,
                    )
                    await asyncio.sleep(self._retry_delay)
                    continue
                logger.warning("AniList %s failed: %s", label, type(exc).__name__)
                return None
        return None
