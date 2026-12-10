import asyncio
import logging
import re
from datetime import datetime, timedelta

import aiohttp
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

logger = logging.getLogger(__name__)

JIKAN_BASE = "https://api.jikan.moe/v4"

# Jikan's listing/search endpoints are known to be intermittently slow (504
# Gateway Time-out) even when the API is otherwise up, so a couple of quick
# retries smooth over most transient failures without masking a real outage.
_MAX_ATTEMPTS = 3
_RETRY_DELAY_SECONDS = 1.5

# Short-lived cache of the last fetched "currently airing" list. This both
# avoids re-hitting Jikan for every message and lets follow-up questions
# about a title just shown (e.g. tapping a button, or typing its name)
# resolve instantly instead of risking another flaky live search call.
_AIRING_CACHE_TTL_SECONDS = 600
_airing_cache: dict | None = None  # {"shows": [...], "fetched_at": datetime}


def _extract_trailer_url(trailer: dict | None) -> str | None:
    """Jikan's trailer.url/youtube_id are often null even when a trailer
    exists — embed_url usually still has the YouTube id in its path."""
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


async def _get_json(url: str, log_label: str) -> dict | None:
    """GET a Jikan URL, retrying transient 5xx/connection errors. Returns the
    parsed JSON body on success, or None if every attempt failed."""
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        try:
            # Jikan's edge cache is keyed on Accept-Encoding (Vary header); aiohttp's
            # default "gzip, deflate" header lands on an uncached bucket that forces a
            # live (currently flaky) upstream fetch, while omitting it hits the cache.
            async with aiohttp.ClientSession(
                skip_auto_headers=["Accept-Encoding"]
            ) as session:
                async with session.get(url) as r:
                    data = await r.json()
                    if r.status == 200:
                        return data
                    if r.status >= 500 and attempt < _MAX_ATTEMPTS:
                        logger.info(
                            "[anime] %s returned %s (attempt %s/%s), retrying: %s",
                            log_label,
                            r.status,
                            attempt,
                            _MAX_ATTEMPTS,
                            data,
                        )
                        await asyncio.sleep(_RETRY_DELAY_SECONDS)
                        continue
                    logger.warning("[anime] %s returned %s: %s", log_label, r.status, data)
                    return None
        except Exception as e:
            if attempt < _MAX_ATTEMPTS:
                logger.info(
                    "[anime] %s request error (attempt %s/%s), retrying: %s",
                    log_label,
                    attempt,
                    _MAX_ATTEMPTS,
                    e,
                )
                await asyncio.sleep(_RETRY_DELAY_SECONDS)
                continue
            logger.warning("[anime] %s request error: %s", log_label, e)
            return None
    return None


async def get_currently_airing(limit: int = 5) -> list[dict]:
    global _airing_cache

    now = datetime.now()
    if _airing_cache and (now - _airing_cache["fetched_at"]) < timedelta(
        seconds=_AIRING_CACHE_TTL_SECONDS
    ):
        return _airing_cache["shows"][:limit]

    # No query string on purpose: Jikan serves a cached (occasionally stale)
    # response for the bare URL, but any query string (e.g. ?limit=) is a
    # distinct cache key that forces a live MyAnimeList fetch — which is far
    # less reliable. Slice to `limit` client-side instead.
    data = await _get_json(f"{JIKAN_BASE}/seasons/now", "seasons/now")
    if data is None:
        # Fall back to a stale cache rather than nothing, if we have one.
        return _airing_cache["shows"][:limit] if _airing_cache else []

    shows = []
    for a in data.get("data", []):
        images = a.get("images", {})
        image_url = images.get("jpg", {}).get("large_image_url") or images.get(
            "jpg", {}
        ).get("image_url")
        shows.append(
            {
                "mal_id": a.get("mal_id"),
                "title": a["title"],
                "score": a.get("score", "N/A"),
                "synopsis": (a.get("synopsis") or "")[:120] + "...",
                "url": a.get("url", ""),
                "image_url": image_url,
                "trailer_url": _extract_trailer_url(a.get("trailer")),
            }
        )

    _airing_cache = {"shows": shows, "fetched_at": now}
    return shows[:limit]


def _find_cached_show(predicate) -> dict | None:
    if not _airing_cache:
        return None
    return next((s for s in _airing_cache["shows"] if predicate(s)), None)


def get_cached_show_by_id(mal_id: str | int) -> dict | None:
    """Look up a show from the last fetched airing list by its MAL id."""
    return _find_cached_show(lambda s: str(s.get("mal_id")) == str(mal_id))


def _find_cached_show_by_title(query: str) -> dict | None:
    """Loose title match against the last fetched airing list."""
    query_lower = query.strip().lower()
    if not query_lower:
        return None
    return _find_cached_show(
        lambda s: query_lower in s["title"].lower() or s["title"].lower() in query_lower
    )


def build_airing_keyboard(shows: list[dict]) -> InlineKeyboardMarkup | None:
    """One button per show so users can tap to pick instead of retyping titles."""
    buttons = [s for s in shows if s.get("mal_id") is not None]
    if not buttons:
        return None
    rows = [
        [
            InlineKeyboardButton(
                text=s["title"][:40], callback_data=f"anime_pick|{s['mal_id']}"
            )
        ]
        for s in buttons
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def search_anime(query: str) -> dict | None:
    # Check the recently-fetched airing list first — it's already cached and
    # already has poster images, so this avoids an extra (and flakier) live
    # search call entirely when the title was just shown to the user.
    cached = _find_cached_show_by_title(query)
    if cached:
        return {
            "title": cached["title"],
            "score": cached["score"],
            "status": "Currently Airing",
            "synopsis": cached["synopsis"],
            "url": cached["url"],
            "image_url": cached["image_url"],
            "trailer_url": cached.get("trailer_url"),
        }

    data = await _get_json(f"{JIKAN_BASE}/anime?q={query}&limit=1", "search")
    if data is None:
        return None
    results = data.get("data", [])
    if not results:
        return None
    a = results[0]
    images = a.get("images", {})
    image_url = images.get("jpg", {}).get("large_image_url") or images.get(
        "jpg", {}
    ).get("image_url")
    return {
        "title": a["title"],
        "score": a.get("score", "N/A"),
        "status": a.get("status", ""),
        "synopsis": (a.get("synopsis") or "")[:200] + "...",
        "url": a.get("url", ""),
        "image_url": image_url,
        "trailer_url": _extract_trailer_url(a.get("trailer")),
    }


def format_airing(shows: list[dict]) -> str:
    if not shows:
        return (
            "*Аніме цього сезону* 📺\n\n"
            "Зараз немає свіжих даних (Jikan/MyAnimeList, здається, тимчасово "
            "недоступний). Спробуй ще раз трохи пізніше!"
        )
    # Titles/scores are listed on the buttons below, so the text stays short
    # instead of repeating the same list twice.
    return "*Аніме цього сезону* 📺\n\nОбери, що тебе цікавить 👇"
