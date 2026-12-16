"""Genshin Impact static catalog via genshin.dev (genshin.jmp.blue). No auth / cookies."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

import aiohttp

from yuko.domain.franchise import CatalogEntry
from yuko.integrations.catalog_names import CatalogNameResolver, default_genshin_name_resolver
from yuko.integrations.franchise import format_entry_context, slugify_entity

logger = logging.getLogger(__name__)

DEFAULT_GENSHIN_BASE = "https://genshin.jmp.blue"
FRANCHISE_ID = "genshin"
DISPLAY_NAME = "Genshin Impact"

# Fail fast: never hold a turn for minutes waiting on the static API.
_MAX_ATTEMPTS = 2
_RETRY_DELAY_SECONDS = 0.35
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=6, connect=2.5, sock_read=4)
_INDEX_CACHE_TTL_SECONDS = 900
_ENTRY_CACHE_TTL_SECONDS = 900

# Search these entity types first (café chatter: characters + weapons).
_DEFAULT_KINDS: tuple[str, ...] = ("characters", "weapons")

MATCH_KEYWORDS: tuple[str, ...] = (
    "genshin",
    "геншин",
    "геншін",
    "teyvat",
    "тейват",
    "hoyoverse",
    "mihoyo",
    "хойо",
    "archon",
    "архонт",
    "vision bearer",
    "primogem",
    "примогем",
    "spiral abyss",
    "abyss",
    "inazuma",
    "mondstadt",
    "liyue",
    "sumeru",
    "fontaine",
    "natlan",
    "snezhnaya",
    "геншин impact",
    "gi ",
    " gi",
)


def _truncate(text: str, limit: int) -> str:
    value = (text or "").strip()
    if len(value) <= limit:
        return value
    return value[: limit - 3].rstrip() + "..."


class GenshinDevClient:
    """FranchiseCatalog for Genshin Impact static fan data (genshin.dev)."""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_GENSHIN_BASE,
        timeout: aiohttp.ClientTimeout | None = None,
        max_attempts: int = _MAX_ATTEMPTS,
        retry_delay: float = _RETRY_DELAY_SECONDS,
        lang: str = "en",
        name_resolver: CatalogNameResolver | None = None,
    ) -> None:
        self._base = (base_url or DEFAULT_GENSHIN_BASE).rstrip("/")
        self._timeout = timeout or _REQUEST_TIMEOUT
        self._max_attempts = max(1, max_attempts)
        self._retry_delay = max(0.0, retry_delay)
        self._lang = lang or "en"
        self._names = name_resolver or default_genshin_name_resolver()
        self._index_cache: dict[str, tuple[datetime, list[str]]] = {}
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
        # Standalone "gi" / "GI" as a token is noisy; require genshin-ish neighbors or full phrase.
        for keyword in MATCH_KEYWORDS:
            if keyword in ("gi ", " gi"):
                continue
            if keyword in lower:
                return True
        # "GI" only when paired with game-ish words already covered above, or explicit "genshin".
        return False

    async def search(self, query: str, *, kinds: Sequence[str] | None = None) -> CatalogEntry | None:
        needle = (query or "").strip()
        if not needle:
            return None
        type_order = tuple(kinds) if kinds else _DEFAULT_KINDS
        candidates = self._names.candidates(needle)
        # 1) Direct id hit (albedo, hu-tao, skyward-blade) — try Latinized forms first.
        tried_slugs: set[str] = set()
        for candidate in candidates:
            slug = slugify_entity(candidate)
            if not slug or slug in tried_slugs:
                continue
            tried_slugs.add(slug)
            for kind in type_order:
                entry = await self.get(kind, slug)
                if entry is not None:
                    return entry
                # Same host for all kinds — one transport failure means stop.
                if self._last_transport_error:
                    return None
        # 2) Index scan: substring / slug match against known ids and display names.
        for kind in type_order:
            index = await self._list_ids(kind)
            if self._last_transport_error and not index:
                return None
            if not index:
                continue
            for candidate in candidates:
                slug = slugify_entity(candidate)
                match_id = _best_index_match(candidate, slug, index)
                if match_id:
                    entry = await self.get(kind, match_id)
                    if entry is not None:
                        return entry
                    if self._last_transport_error:
                        return None
        return None

    async def get(self, kind: str, entity_id: str) -> CatalogEntry | None:
        kind_key = (kind or "").strip().lower()
        raw_id = (entity_id or "").strip()
        entity_key = slugify_entity(raw_id)
        if not entity_key:
            entity_key = slugify_entity(self._names.latin_query(raw_id))
        if not entity_key:
            entity_key = raw_id.lower()
        if not kind_key or not entity_key:
            return None
        cache_key = f"{kind_key}:{entity_key}:{self._lang}"
        cached = self._cached_entry(cache_key)
        if cached is not None:
            return cached
        path = f"/{kind_key}/{quote(entity_key)}?lang={quote(self._lang)}"
        data = await self._get_json(path, f"{kind_key}/{entity_key}")
        if not isinstance(data, dict) or not data:
            return None
        # API returns string error bodies for missing entities sometimes; require a name.
        name = str(data.get("name") or "").strip()
        if not name:
            return None
        entry = self._entry_from_payload(kind_key, entity_key, data)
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

    async def _list_ids(self, kind: str) -> list[str]:
        kind_key = kind.strip().lower()
        now = datetime.now()
        hit = self._index_cache.get(kind_key)
        if hit is not None:
            fetched_at, ids = hit
            if now - fetched_at < timedelta(seconds=_INDEX_CACHE_TTL_SECONDS):
                return list(ids)
        data = await self._get_json(f"/{kind_key}", f"list:{kind_key}")
        if not isinstance(data, list):
            return list(hit[1]) if hit else []
        ids = [str(item).strip() for item in data if str(item).strip()]
        self._index_cache[kind_key] = (now, ids)
        return list(ids)

    def _cached_entry(self, cache_key: str) -> CatalogEntry | None:
        hit = self._entry_cache.get(cache_key)
        if hit is None:
            return None
        fetched_at, entry = hit
        if datetime.now() - fetched_at > timedelta(seconds=_ENTRY_CACHE_TTL_SECONDS):
            self._entry_cache.pop(cache_key, None)
            return None
        return entry

    def _entry_from_payload(self, kind: str, entity_id: str, data: dict[str, Any]) -> CatalogEntry:
        name = str(data.get("name") or entity_id).strip()
        if kind == "characters":
            summary = _truncate(str(data.get("description") or ""), 280)
            attributes = {
                "Title": str(data.get("title") or ""),
                "Element": str(data.get("vision") or data.get("vision_key") or ""),
                "Weapon": str(data.get("weapon") or data.get("weapon_type") or ""),
                "Nation": str(data.get("nation") or ""),
                "Rarity": str(data.get("rarity") or ""),
                "Affiliation": str(data.get("affiliation") or ""),
            }
            image_url = f"{self._base}/characters/{entity_id}/card"
        elif kind == "weapons":
            summary = _truncate(str(data.get("passiveDesc") or data.get("passiveName") or ""), 280)
            attributes = {
                "Type": str(data.get("type") or ""),
                "Rarity": str(data.get("rarity") or ""),
                "Base ATK": str(data.get("baseAttack") or ""),
                "Substat": str(data.get("subStat") or ""),
                "Passive": str(data.get("passiveName") or ""),
                "Location": str(data.get("location") or ""),
            }
            image_url = f"{self._base}/weapons/{entity_id}/icon"
        else:
            summary = _truncate(str(data.get("description") or data.get("name") or ""), 280)
            attributes = {
                key: str(value)
                for key, value in data.items()
                if key != "name" and isinstance(value, (str, int, float)) and value != ""
            }
            image_url = f"{self._base}/{kind}/{entity_id}/icon"
        attributes = {key: value for key, value in attributes.items() if value}
        return CatalogEntry(
            franchise_id=self.franchise_id,
            kind=kind.rstrip("s") if kind.endswith("s") else kind,
            entity_id=entity_id,
            name=name,
            summary=summary,
            image_url=image_url,
            source_url=f"{self._base}/{kind}/{entity_id}",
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
                        logger.warning("Genshin %s returned %s", label, response.status)
                        return None
            except Exception as exc:
                if attempt < self._max_attempts:
                    logger.info(
                        "Genshin %s error on attempt %s: %s",
                        label,
                        attempt,
                        type(exc).__name__,
                    )
                    await asyncio.sleep(self._retry_delay)
                    continue
                self._last_transport_error = True
                logger.warning("Genshin %s failed: %s", label, type(exc).__name__)
                return None
        return None


def _best_index_match(query: str, slug: str, index: list[str]) -> str | None:
    q = query.strip().lower()
    s = slug.strip().lower()
    if not q and not s:
        return None
    # Exact slug
    for item in index:
        if item == s or item == q:
            return item
    # Substring either way (hu tao ↔ hu-tao)
    compact_q = q.replace(" ", "").replace("-", "")
    for item in index:
        compact_i = item.replace("-", "").replace(" ", "")
        readable = item.replace("-", " ")
        if s and (s in item or item in s):
            return item
        if q and (q in readable or readable in q):
            return item
        if compact_q and compact_q == compact_i:
            return item
    return None
