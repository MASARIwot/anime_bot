"""Genshin Impact catalog via Project Amber (gi.yatta.moe). No auth / cookies.

One live public host: current playable roster plus character splash/icon PNGs.
A miss stays a miss — no secondary genshin.dev / gsi.fly.dev chain.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse, quote

import aiohttp

from yuko.integrations.http_session import request_timeout_kwargs, session_scope

from yuko.domain.franchise import CatalogEntry
from yuko.integrations.catalog_names import CatalogNameResolver, default_genshin_name_resolver
from yuko.integrations.franchise import format_entry_context

logger = logging.getLogger(__name__)

DEFAULT_GENSHIN_BASE = "https://gi.yatta.moe/api/v2/en"
DEFAULT_GENSHIN_ASSET_BASE = "https://gi.yatta.moe/assets/UI"
FRANCHISE_ID = "genshin"
DISPLAY_NAME = "Genshin Impact"

# Fail fast: never hold a turn for minutes waiting on the catalog.
_MAX_ATTEMPTS = 2
_RETRY_DELAY_SECONDS = 0.35
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=6, connect=2.5, sock_read=4)
_INDEX_CACHE_TTL_SECONDS = 900
_ENTRY_CACHE_TTL_SECONDS = 900
# Telegram sendPhoto by URL is capped at 5 MB.
_MAX_PHOTO_BYTES = 5 * 1024 * 1024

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

_ELEMENT_LABELS: dict[str, str] = {
    "fire": "Pyro",
    "pyro": "Pyro",
    "water": "Hydro",
    "hydro": "Hydro",
    "wind": "Anemo",
    "anemo": "Anemo",
    "electric": "Electro",
    "electro": "Electro",
    "ice": "Cryo",
    "cryo": "Cryo",
    "rock": "Geo",
    "geo": "Geo",
    "grass": "Dendro",
    "dendro": "Dendro",
}

_WEAPON_LABELS: dict[str, str] = {
    "weapon_sword_one_hand": "Sword",
    "sword": "Sword",
    "weapon_claymore": "Claymore",
    "claymore": "Claymore",
    "weapon_pole": "Polearm",
    "polearm": "Polearm",
    "pole": "Polearm",
    "weapon_catalyst": "Catalyst",
    "catalyst": "Catalyst",
    "weapon_bow": "Bow",
    "bow": "Bow",
}


def _truncate(text: str, limit: int) -> str:
    value = (text or "").strip()
    if len(value) <= limit:
        return value
    return value[: limit - 3].rstrip() + "..."


def _compact_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (value or "").lower())


def _pretty_token(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    return text[:1].upper() + text[1:].lower()


def _element_label(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    return _ELEMENT_LABELS.get(raw.lower(), _pretty_token(raw))


def _weapon_label(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    key = raw.lower()
    if key in _WEAPON_LABELS:
        return _WEAPON_LABELS[key]
    stripped = key.removeprefix("weapon_")
    return _WEAPON_LABELS.get(stripped, _pretty_token(raw.replace("_", " ")))


def _nation_label(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    return raw.replace("_", " ").title()


def default_asset_base(api_base: str) -> str:
    """Map ``https://host/api/v2/en`` → ``https://host/assets/UI``."""
    parsed = urlparse((api_base or "").strip() or DEFAULT_GENSHIN_BASE)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}/assets/UI"
    return DEFAULT_GENSHIN_ASSET_BASE


def splash_url_for_icon(icon: str, *, asset_base: str) -> str | None:
    name = (icon or "").strip()
    if not name.startswith("UI_AvatarIcon_"):
        return None
    suffix = name[len("UI_AvatarIcon_") :]
    if not suffix:
        return None
    return f"{asset_base.rstrip('/')}/UI_Gacha_AvatarImg_{suffix}.png"


def icon_url(icon: str, *, asset_base: str) -> str | None:
    name = (icon or "").strip()
    if not name:
        return None
    return f"{asset_base.rstrip('/')}/{name}.png"


class GenshinCatalogClient:
    """FranchiseCatalog against Project Amber (gi.yatta.moe)."""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_GENSHIN_BASE,
        asset_base: str | None = None,
        timeout: aiohttp.ClientTimeout | None = None,
        max_attempts: int = _MAX_ATTEMPTS,
        retry_delay: float = _RETRY_DELAY_SECONDS,
        name_resolver: CatalogNameResolver | None = None,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._base = (base_url or DEFAULT_GENSHIN_BASE).rstrip("/")
        self._assets = (asset_base or default_asset_base(self._base)).rstrip("/")
        self._timeout = timeout or _REQUEST_TIMEOUT
        self._max_attempts = max(1, max_attempts)
        self._retry_delay = max(0.0, retry_delay)
        self._names = name_resolver or default_genshin_name_resolver()
        self._session = session
        self._index_cache: dict[str, tuple[datetime, list[dict[str, Any]]]] = {}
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
        type_order = tuple(kinds) if kinds else _DEFAULT_KINDS
        if needle.isdigit():
            for kind in type_order:
                entry = await self.get(kind, needle)
                if entry is not None:
                    return entry
                if self._last_transport_error:
                    return None
            return None

        candidates = self._names.candidates(needle)
        for kind in type_order:
            kind_key = _normalize_kind(kind)
            if kind_key is None:
                continue
            index = await self._list_kind(kind_key)
            if self._last_transport_error and not index:
                return None
            if not index:
                continue
            for candidate in candidates:
                match = _best_index_match(candidate, index) or _best_index_match(needle, index)
                if match is None:
                    continue
                entity_id = str(match.get("id") or "").strip()
                if not entity_id:
                    continue
                entry = await self.get(kind_key, entity_id)
                if entry is not None:
                    return entry
                if self._last_transport_error:
                    return None
        return None

    async def get(self, kind: str, entity_id: str) -> CatalogEntry | None:
        kind_key = _normalize_kind(kind)
        raw_id = (entity_id or "").strip()
        if kind_key is None or not raw_id:
            return None
        if not _looks_like_id(raw_id):
            return await self.search(raw_id, kinds=(kind_key,))

        cache_key = f"{kind_key}:{raw_id}"
        cached = self._cached_entry(cache_key)
        if cached is not None:
            return cached

        path_kind = _yatta_path_kind(kind_key)
        data = await self._get_json(
            f"/{path_kind}/{quote(raw_id, safe='-')}",
            f"{kind_key}/{raw_id}",
        )
        payload = _unwrap_data(data)
        if not isinstance(payload, dict) or not payload:
            return None
        name = str(payload.get("name") or "").strip()
        if not name:
            return None
        image_url = await self._image_for(kind_key, payload)
        entry = self._entry_from_payload(kind_key, raw_id, payload, image_url=image_url)
        self._entry_cache[cache_key] = (datetime.now(), entry)
        return entry

    def format_context(self, entry: CatalogEntry, *, as_of: str | None = None) -> str:
        return format_entry_context(entry, source_label=f"{self.display_name} ({entry.kind})", as_of=as_of)

    async def list_characters(self, *, limit: int = 12, offset: int = 0) -> list[CatalogEntry]:
        """Browseable character cards with splash art when available."""
        index = await self._list_kind("characters")
        if not index:
            return []
        ordered = sorted(
            index,
            key=lambda row: str(row.get("name") or row.get("id") or "").casefold(),
        )
        start = max(0, offset)
        end = start + max(1, limit)
        entries: list[CatalogEntry] = []
        for row in ordered[start:end]:
            entity_id = str(row.get("id") or "").strip()
            if not entity_id:
                continue
            entry = await self.get("characters", entity_id)
            if entry is not None:
                entries.append(entry)
        return entries

    def vision_hint(self, *, as_of: str | None = None) -> str:
        stamp = f", {as_of}" if as_of else ""
        return (
            f"[User is discussing {self.display_name} while sharing media{stamp}. "
            "Lean on Genshin lore/UI/character context when the screenshot fits; "
            "say honestly if the image is unclear or unrelated.]"
        )

    async def _list_kind(self, kind: str) -> list[dict[str, Any]]:
        now = datetime.now()
        hit = self._index_cache.get(kind)
        if hit is not None:
            fetched_at, rows = hit
            if now - fetched_at < timedelta(seconds=_INDEX_CACHE_TTL_SECONDS):
                return list(rows)
        data = await self._get_json(f"/{_yatta_path_kind(kind)}", f"list:{kind}")
        payload = _unwrap_data(data)
        items = payload.get("items") if isinstance(payload, dict) else None
        rows: list[dict[str, Any]] = []
        if isinstance(items, dict):
            for entity_id, row in items.items():
                if not isinstance(row, dict):
                    continue
                item = dict(row)
                item.setdefault("id", entity_id)
                rows.append(item)
        elif isinstance(items, list):
            rows = [item for item in items if isinstance(item, dict)]
        if rows:
            self._index_cache[kind] = (now, rows)
            return list(rows)
        if hit is not None:
            return list(hit[1])
        return []

    def _cached_entry(self, cache_key: str) -> CatalogEntry | None:
        hit = self._entry_cache.get(cache_key)
        if hit is None:
            return None
        fetched_at, entry = hit
        if datetime.now() - fetched_at > timedelta(seconds=_ENTRY_CACHE_TTL_SECONDS):
            self._entry_cache.pop(cache_key, None)
            return None
        return entry

    async def _image_for(self, kind: str, payload: dict[str, Any]) -> str | None:
        icon = str(payload.get("icon") or "").strip()
        if kind == "characters":
            splash = splash_url_for_icon(icon, asset_base=self._assets)
            if splash and await self._photo_ok(splash):
                return splash
        fallback = icon_url(icon, asset_base=self._assets)
        if fallback and await self._photo_ok(fallback):
            return fallback
        return fallback

    def _entry_from_payload(
        self,
        kind: str,
        entity_id: str,
        data: dict[str, Any],
        *,
        image_url: str | None,
    ) -> CatalogEntry:
        name = str(data.get("name") or entity_id).strip()
        if kind == "characters":
            fetter = data.get("fetter") if isinstance(data.get("fetter"), dict) else {}
            title = str((fetter or {}).get("title") or data.get("title") or "").strip()
            summary = _truncate(str((fetter or {}).get("detail") or title or ""), 280)
            attributes = {
                "Title": title,
                "Element": _element_label(data.get("element")),
                "Weapon": _weapon_label(data.get("weaponType") or data.get("weapon")),
                "Nation": _nation_label(data.get("region") or data.get("nation")),
                "Rarity": str(data.get("rank") or data.get("rarity") or ""),
                "Affiliation": str((fetter or {}).get("native") or data.get("affiliation") or ""),
                "Constellation": str((fetter or {}).get("constellation") or ""),
            }
            route = str(data.get("route") or name).strip().replace(" ", "_")
            source_url = f"https://gi.yatta.moe/en/archive/avatar/{entity_id}"
            if route:
                source_url = f"https://gi.yatta.moe/en/archive/avatar/{entity_id}/{quote(route)}"
        else:
            summary = _truncate(str(data.get("description") or ""), 280)
            attributes = {
                "Type": _weapon_label(data.get("type")),
                "Rarity": str(data.get("rank") or data.get("rarity") or ""),
            }
            source_url = f"https://gi.yatta.moe/en/archive/weapon/{entity_id}"
        attributes = {key: value for key, value in attributes.items() if value}
        entry_kind = "character" if kind == "characters" else "weapon" if kind == "weapons" else kind
        return CatalogEntry(
            franchise_id=self.franchise_id,
            kind=entry_kind,
            entity_id=entity_id,
            name=name,
            summary=summary,
            image_url=image_url,
            source_url=source_url,
            attributes=attributes,
        )

    async def _photo_ok(self, url: str) -> bool:
        """True when the asset is a Telegram-sendable image. Same host as the catalog."""
        for attempt in range(1, self._max_attempts + 1):
            try:
                async with session_scope(
                    self._session,
                    timeout=self._timeout,
                    session_cls=aiohttp.ClientSession,
                ) as session:
                    async with session.head(url, allow_redirects=True, **request_timeout_kwargs(self._session, self._timeout)) as response:
                        if response.status != 200:
                            return False
                        length = response.headers.get("Content-Length")
                        if length:
                            try:
                                if int(length) > _MAX_PHOTO_BYTES:
                                    return False
                            except ValueError:
                                pass
                        ctype = (response.headers.get("Content-Type") or "").lower()
                        if ctype and not ctype.startswith("image/") and "octet-stream" not in ctype:
                            return False
                        return True
            except Exception as exc:
                if attempt < self._max_attempts:
                    await asyncio.sleep(self._retry_delay)
                    continue
                logger.info("Genshin media HEAD failed for %s: %s", url, type(exc).__name__)
                return False
        return False

    async def _get_json(self, path: str, label: str) -> Any | None:
        url = f"{self._base}{path}"
        self._last_transport_error = False
        for attempt in range(1, self._max_attempts + 1):
            try:
                async with session_scope(
                    self._session,
                    timeout=self._timeout,
                    session_cls=aiohttp.ClientSession,
                ) as session:
                    async with session.get(url, **request_timeout_kwargs(self._session, self._timeout)) as response:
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


def _unwrap_data(data: Any) -> Any:
    if isinstance(data, dict) and "data" in data:
        return data.get("data")
    return data


def _normalize_kind(kind: str) -> str | None:
    key = (kind or "").strip().lower()
    if key in {"characters", "character", "avatar", "avatars"}:
        return "characters"
    if key in {"weapons", "weapon"}:
        return "weapons"
    return None


def _looks_like_id(value: str) -> bool:
    text = (value or "").strip()
    if not text:
        return False
    if text.isdigit():
        return True
    # Traveler variants: 10000005-pyro
    return bool(re.fullmatch(r"\d{5,}-\w+", text))


def _best_index_match(query: str, index: list[dict[str, Any]]) -> dict[str, Any] | None:
    needle = (query or "").strip().lower()
    compact_q = _compact_name(query)
    if not needle and not compact_q:
        return None

    def name_of(item: dict[str, Any]) -> str:
        return str(item.get("name") or "").strip()

    for item in index:
        if name_of(item).lower() == needle:
            return item
    for item in index:
        if compact_q and _compact_name(name_of(item)) == compact_q:
            return item

    token_hits: list[dict[str, Any]] = []
    for item in index:
        tokens = [part for part in re.split(r"[\s\-]+", name_of(item).lower()) if part]
        if needle and needle in tokens:
            token_hits.append(item)
        elif compact_q and any(_compact_name(part) == compact_q for part in tokens):
            token_hits.append(item)
    unique_token = _unique_by_name(token_hits)
    if unique_token is not None:
        return unique_token

    substring_hits: list[dict[str, Any]] = []
    for item in index:
        name = name_of(item).lower()
        if needle and (needle in name or name in needle):
            substring_hits.append(item)
    return _unique_by_name(substring_hits) or (substring_hits[0] if len(substring_hits) == 1 else None)


def _unique_by_name(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not rows:
        return None
    names = {str(item.get("name") or "").strip().lower() for item in rows}
    if len(names) == 1:
        return rows[0]
    return None


# Kind path on yatta is /avatar and /weapon, not /characters. Map before request.
_KIND_PATH = {"characters": "avatar", "weapons": "weapon"}


def _yatta_path_kind(kind: str) -> str:
    return _KIND_PATH.get(kind, kind)
