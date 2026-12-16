"""Genshin Impact catalog via gsi.fly.dev (gshimpact API). No auth / cookies.

Prefer this host when genshin.dev / genshin.jmp.blue are unreachable (502/521).
Shape: paginated `{page,results}`, numeric ids, `/characters/search?name=`.
Catalog may be stale (~51 characters) relative to genshin.dev.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

import aiohttp

from yuko.domain.franchise import CatalogEntry
from yuko.integrations.catalog_names import CatalogNameResolver, default_genshin_name_resolver, title_case_latin
from yuko.integrations.franchise import format_entry_context
from yuko.integrations.genshin import DISPLAY_NAME, FRANCHISE_ID, MATCH_KEYWORDS

logger = logging.getLogger(__name__)

DEFAULT_GSI_FLY_BASE = "https://gsi.fly.dev"

_MAX_ATTEMPTS = 2
_RETRY_DELAY_SECONDS = 0.35
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=6, connect=2.5, sock_read=4)
_INDEX_CACHE_TTL_SECONDS = 900
_ENTRY_CACHE_TTL_SECONDS = 900

_IMAGE_URL_RE = re.compile(
    r"^https?://\S+\.(?:png|jpe?g|webp|gif)(?:\?\S*)?$",
    re.IGNORECASE,
)
# gsi /media often lists YouTube trailers instead of direct art; Telegram can attach the thumb.
_YOUTUBE_ID_RE = re.compile(
    r"(?:youtube\.com/(?:watch\?v=|shorts/|embed/)|youtu\.be/)([A-Za-z0-9_-]{6,})",
    re.IGNORECASE,
)


def _truncate(text: str, limit: int) -> str:
    value = (text or "").strip()
    if len(value) <= limit:
        return value
    return value[: limit - 3].rstrip() + "..."


def _join_list(value: Any) -> str:
    if isinstance(value, list):
        parts = [str(item).strip() for item in value if str(item).strip()]
        return ", ".join(parts)
    if value is None:
        return ""
    return str(value).strip()


def _pretty_rarity(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    match = re.match(r"^(\d+)_star$", text, re.IGNORECASE)
    if match:
        return match.group(1)
    return text


def _title_case_name(query: str) -> str:
    """gsi search is case-sensitive; 'hu tao' must become 'Hu Tao'."""
    return title_case_latin(query)


def _name_candidates(query: str, resolver: CatalogNameResolver) -> list[str]:
    return list(resolver.candidates(query))


def _compact_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (value or "").lower())


def _youtube_thumbnail(url: str) -> str | None:
    """Turn a YouTube watch/share URL into a direct JPEG Telegram can send_photo."""
    match = _YOUTUBE_ID_RE.search((url or "").strip())
    if not match:
        return None
    video_id = match.group(1)
    return f"https://img.youtube.com/vi/{video_id}/hqdefault.jpg"


def _as_image_url(value: str) -> str | None:
    text = (value or "").strip()
    if not text:
        return None
    if _IMAGE_URL_RE.match(text):
        return text
    return _youtube_thumbnail(text)


def _first_image_url(payload: Any) -> str | None:
    """Walk media/detail JSON for a direct image URL (or YouTube thumb) when present."""
    if isinstance(payload, str):
        return _as_image_url(payload)
    if isinstance(payload, list):
        for item in payload:
            hit = _first_image_url(item)
            if hit:
                return hit
        return None
    if isinstance(payload, dict):
        # Prefer stills / artwork before video-derived thumbs.
        for key in (
            "image_url",
            "image",
            "icon",
            "portrait",
            "card",
            "artwork",
            "url",
            "videos",
            "cameos",
            "promotion",
            "birthday",
            "holiday",
        ):
            if key not in payload:
                continue
            hit = _first_image_url(payload.get(key))
            if hit:
                return hit
        for value in payload.values():
            hit = _first_image_url(value)
            if hit:
                return hit
    return None


class GsiFlyClient:
    """FranchiseCatalog against https://gsi.fly.dev (characters + media)."""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_GSI_FLY_BASE,
        timeout: aiohttp.ClientTimeout | None = None,
        max_attempts: int = _MAX_ATTEMPTS,
        retry_delay: float = _RETRY_DELAY_SECONDS,
        name_resolver: CatalogNameResolver | None = None,
    ) -> None:
        self._base = (base_url or DEFAULT_GSI_FLY_BASE).rstrip("/")
        self._timeout = timeout or _REQUEST_TIMEOUT
        self._max_attempts = max(1, max_attempts)
        self._retry_delay = max(0.0, retry_delay)
        self._names = name_resolver or default_genshin_name_resolver()
        self._index_cache: tuple[datetime, list[dict[str, Any]]] | None = None
        self._entry_cache: dict[str, tuple[datetime, CatalogEntry]] = {}
        self._last_transport_error = False

    @property
    def franchise_id(self) -> str:
        return FRANCHISE_ID

    @property
    def display_name(self) -> str:
        return DISPLAY_NAME

    def matches(self, text: str) -> bool:
        lower = f" {' '.join((text or '').lower().split())} "
        if "genshin impact" in lower or "геншин імпакт" in lower or "геншін імпакт" in lower:
            return True
        for keyword in MATCH_KEYWORDS:
            if keyword in ("gi ", " gi"):
                continue
            if keyword in lower:
                return True
        return False

    async def search(self, query: str, *, kinds: Sequence[str] | None = None) -> CatalogEntry | None:
        needle = (query or "").strip()
        if not needle:
            return None
        type_order = tuple(kinds) if kinds else ("characters",)
        # gsi.fly.dev only exposes characters (no weapons/artifacts).
        if "characters" not in {kind.strip().lower() for kind in type_order}:
            return None

        # Numeric id short-circuit.
        if needle.isdigit():
            return await self.get("characters", needle)

        candidates = _name_candidates(needle, self._names)
        for candidate in candidates:
            results = await self._search_by_name(candidate)
            if self._last_transport_error and not results:
                return None
            match = _best_search_hit(candidate, results) or _best_search_hit(needle, results)
            if match is not None:
                entity_id = str(match.get("id") or "").strip()
                if entity_id:
                    return await self.get("characters", entity_id)

        # Case-sensitive search often misses lowercase chatter — scan cached index.
        index = await self._list_characters()
        if self._last_transport_error and not index:
            return None
        for candidate in candidates:
            match = _best_search_hit(candidate, index)
            if match is not None:
                entity_id = str(match.get("id") or "").strip()
                if entity_id:
                    return await self.get("characters", entity_id)
        return None

    async def get(self, kind: str, entity_id: str) -> CatalogEntry | None:
        kind_key = (kind or "").strip().lower()
        if kind_key not in {"characters", "character"}:
            return None
        entity_key = (entity_id or "").strip()
        if not entity_key:
            return None
        # Accept numeric ids or resolve names via search.
        if not entity_key.isdigit():
            return await self.search(entity_key, kinds=("characters",))

        cache_key = f"characters:{entity_key}"
        cached = self._cached_entry(cache_key)
        if cached is not None:
            return cached

        data = await self._get_json(f"/characters/{quote(entity_key)}", f"characters/{entity_key}")
        result = _unwrap_result(data)
        if not isinstance(result, dict) or not result:
            return None
        name = str(result.get("name") or "").strip()
        if not name:
            return None

        image_url = _first_image_url(result)
        if image_url is None:
            media = await self._get_json(
                f"/characters/{quote(entity_key)}/media",
                f"characters/{entity_key}/media",
            )
            media_result = _unwrap_result(media) if media is not None else None
            image_url = _first_image_url(media_result)

        entry = self._entry_from_payload(entity_key, result, image_url=image_url)
        self._entry_cache[cache_key] = (datetime.now(), entry)
        return entry

    def format_context(self, entry: CatalogEntry, *, as_of: str | None = None) -> str:
        return format_entry_context(entry, source_label=f"{self.display_name} ({entry.kind})", as_of=as_of)

    def vision_hint(self, *, as_of: str | None = None) -> str:
        stamp = f", {as_of}" if as_of else ""
        return (
            f"[User is discussing {self.display_name} while sharing media{stamp}. "
            "Lean on Genshin lore/UI/character context when the screenshot fits; "
            "say honestly if the image is unclear or unrelated.]"
        )

    async def _search_by_name(self, name: str) -> list[dict[str, Any]]:
        path = f"/characters/search?name={quote(name)}"
        data = await self._get_json(path, f"search:{name}")
        if not isinstance(data, dict):
            return []
        results = data.get("results")
        if not isinstance(results, list):
            return []
        return [item for item in results if isinstance(item, dict)]

    async def _list_characters(self) -> list[dict[str, Any]]:
        now = datetime.now()
        if self._index_cache is not None:
            fetched_at, rows = self._index_cache
            if now - fetched_at < timedelta(seconds=_INDEX_CACHE_TTL_SECONDS):
                return list(rows)

        collected: list[dict[str, Any]] = []
        page = 1
        total_pages = 1
        while page <= total_pages and page <= 20:
            data = await self._get_json(f"/characters?page={page}", f"list:page:{page}")
            if not isinstance(data, dict):
                break
            results = data.get("results")
            if isinstance(results, list):
                collected.extend(item for item in results if isinstance(item, dict))
            try:
                total_pages = max(1, int(data.get("total_pages") or 1))
            except (TypeError, ValueError):
                total_pages = 1
            if self._last_transport_error:
                break
            page += 1

        if collected:
            self._index_cache = (now, collected)
        elif self._index_cache is not None:
            return list(self._index_cache[1])
        return list(collected)

    def _cached_entry(self, cache_key: str) -> CatalogEntry | None:
        hit = self._entry_cache.get(cache_key)
        if hit is None:
            return None
        fetched_at, entry = hit
        if datetime.now() - fetched_at > timedelta(seconds=_ENTRY_CACHE_TTL_SECONDS):
            self._entry_cache.pop(cache_key, None)
            return None
        return entry

    def _entry_from_payload(
        self,
        entity_id: str,
        data: dict[str, Any],
        *,
        image_url: str | None,
    ) -> CatalogEntry:
        name = str(data.get("name") or entity_id).strip()
        titles = _join_list(data.get("title"))
        summary_bits = [part for part in (titles, str(data.get("constellation") or "").strip()) if part]
        summary = _truncate(" — ".join(summary_bits), 280)
        attributes = {
            "Title": titles,
            "Element": str(data.get("vision") or ""),
            "Weapon": str(data.get("weapon") or ""),
            "Nation": _join_list(data.get("region")),
            "Rarity": _pretty_rarity(data.get("rarity")),
            "Affiliation": _join_list(data.get("affiliation")),
            "Constellation": str(data.get("constellation") or ""),
            "Birthday": str(data.get("birthday") or ""),
        }
        attributes = {key: value for key, value in attributes.items() if value}
        wiki = str(data.get("wiki_url") or "").strip() or None
        return CatalogEntry(
            franchise_id=self.franchise_id,
            kind="character",
            entity_id=entity_id,
            name=name,
            summary=summary,
            image_url=image_url,
            source_url=wiki or f"{self._base}/characters/{entity_id}",
            attributes=attributes,
        )

    async def _get_json(self, path: str, label: str) -> Any | None:
        url = f"{self._base}{path}"
        self._last_transport_error = False
        for attempt in range(1, self._max_attempts + 1):
            try:
                async with aiohttp.ClientSession(
                    timeout=self._timeout,
                    skip_auto_headers=["Accept-Encoding"],
                ) as session:
                    async with session.get(url) as response:
                        if response.status == 404:
                            return None
                        try:
                            data = await response.json(content_type=None)
                        except Exception:
                            data = None
                        if response.status == 200:
                            return data
                        if response.status >= 500 and attempt < self._max_attempts:
                            await asyncio.sleep(self._retry_delay)
                            continue
                        logger.warning("GsiFly %s returned %s", label, response.status)
                        return None
            except Exception as exc:
                if attempt < self._max_attempts:
                    logger.info(
                        "GsiFly %s error on attempt %s: %s",
                        label,
                        attempt,
                        type(exc).__name__,
                    )
                    await asyncio.sleep(self._retry_delay)
                    continue
                self._last_transport_error = True
                logger.warning("GsiFly %s failed: %s", label, type(exc).__name__)
                return None
        return None


def _unwrap_result(data: Any) -> Any:
    if isinstance(data, dict) and "result" in data:
        return data.get("result")
    return data


def _best_search_hit(query: str, results: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not results:
        return None
    needle = (query or "").strip().lower()
    compact_q = _compact_name(query)
    # Exact (case-insensitive) name
    for item in results:
        name = str(item.get("name") or "").strip()
        if name.lower() == needle:
            return item
    # Compact equality (hutao ↔ Hu Tao)
    for item in results:
        name = str(item.get("name") or "").strip()
        if compact_q and _compact_name(name) == compact_q:
            return item
    # Substring either way
    for item in results:
        name = str(item.get("name") or "").strip().lower()
        if needle and (needle in name or name in needle):
            return item
    # Single hit from API search — trust it.
    if len(results) == 1:
        return results[0]
    return None
