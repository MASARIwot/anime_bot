"""Warhammer 40,000 catalog via Wahapedia 11th-edition CSV export. No auth.

Wahapedia publishes datasheets as pipe-separated CSV files and does not run a
query API. This client loads that one live export, matches names locally, and
treats a miss as a miss. Datasheet pages have no unit portraits, so photo asks
stay honest when ``image_url`` is empty.

OpenHammer is a small Railway JSON wrapper with a thinner roster and no art.
Lexicanum's MediaWiki API returned 403 from this environment. The Fandom wiki
has character art, but it is a lore wiki rather than the current unit catalog.
"""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import re
import unicodedata
from collections.abc import Sequence
from datetime import datetime, timedelta
from html import unescape
from typing import Any
from urllib.parse import quote

import aiohttp

from yuko.integrations.http_session import request_timeout_kwargs, session_scope

from yuko.domain.franchise import CatalogEntry
from yuko.integrations.catalog_names import (
    CatalogNameResolver,
    default_warhammer40k_name_resolver,
)
from yuko.integrations.franchise import format_entry_context

logger = logging.getLogger(__name__)

DEFAULT_WARHAMMER40K_BASE = "https://wahapedia.ru/wh40k11ed"
FRANCHISE_ID = "warhammer40k"
DISPLAY_NAME = "Warhammer 40,000"

# Fail fast: never hold a turn for minutes waiting on the export host.
# wahapedia.ru occasionally drops TLS handshakes; a third short attempt still
# stays well under a hanging turn.
_MAX_ATTEMPTS = 3
_RETRY_DELAY_SECONDS = 0.35
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=8, connect=3, sock_read=6)
_INDEX_CACHE_TTL_SECONDS = 900
_ENTRY_CACHE_TTL_SECONDS = 900

_DEFAULT_KINDS: tuple[str, ...] = ("units", "characters")

# Current 11e Epic Hero datasheets that are Primarchs (not successors / tanks).
# Names match Wahapedia CSV after fold_catalog_name; curly apostrophe normalized.
PRIMARCH_NAME_KEYS: frozenset[str] = frozenset(
    {
        "roboute guilliman",
        "lion eljonson",
        "magnus the red",
        "angron",
        "mortarion",
        "fulgrim",
    }
)

MATCH_KEYWORDS: tuple[str, ...] = (
    "warhammer 40,000",
    "warhammer 40k",
    "warhammer40k",
    "warhammer",
    "варгамер",
    "вархаммер",
    "вархамер",
    "40,000",
    "40k",
    "40к",
    "ваха",
    "astartes",
    "астартес",
    "space marine",
    "space marines",
    "космодесант",
    "космодесантник",
    "ultramarines",
    "ультрамарин",
    "primarch",
    "примарх",
    "horus heresy",
    "єресь хоруса",
    "ересь хоруса",
)

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_CSV_HEADERS = {
    "User-Agent": "YukoCatalog/1.0 (Warhammer 40k; +https://wahapedia.ru)",
    "Accept": "text/csv,text/plain,*/*",
}


def _truncate(text: str, limit: int) -> str:
    value = (text or "").strip()
    if len(value) <= limit:
        return value
    return value[: limit - 3].rstrip() + "..."


def strip_html(value: str) -> str:
    text = unescape(_HTML_TAG_RE.sub(" ", value or ""))
    return _WS_RE.sub(" ", text).strip()


def fold_catalog_name(value: str) -> str:
    """Casefold and drop diacritics so Kharn matches Khârn."""
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(text.casefold().split())


def _primarch_name_key(value: str) -> str:
    """Fold a datasheet name into PRIMARCH_NAME_KEYS form (apostrophes dropped)."""
    text = fold_catalog_name(value)
    # ASCII, curly, and modifier apostrophes used in Wahapedia CSV names.
    text = re.sub(r"['’‘`´]", "", text)
    return " ".join(text.split())


def compact_catalog_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", fold_catalog_name(value))


def parse_wahapedia_csv(text: str) -> list[dict[str, str]]:
    """Parse a Wahapedia pipe-separated export, dropping the empty trailing column."""
    raw = (text or "").lstrip("\ufeff")
    if not raw.strip():
        return []
    reader = csv.DictReader(io.StringIO(raw), delimiter="|")
    rows: list[dict[str, str]] = []
    for item in reader:
        if not isinstance(item, dict):
            continue
        row = {
            str(key).strip(): str(value or "").strip()
            for key, value in item.items()
            if key is not None and str(key).strip()
        }
        if row:
            rows.append(row)
    return rows


def _truthy(value: str) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes"}


def _entry_kind(role: str) -> str:
    folded = fold_catalog_name(role)
    if "epic hero" in folded or folded.endswith(" character") or folded == "character":
        return "character"
    return "unit"


class Warhammer40kCatalogClient:
    """FranchiseCatalog against Wahapedia 11th-edition datasheet CSVs."""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_WARHAMMER40K_BASE,
        timeout: aiohttp.ClientTimeout | None = None,
        max_attempts: int = _MAX_ATTEMPTS,
        retry_delay: float = _RETRY_DELAY_SECONDS,
        name_resolver: CatalogNameResolver | None = None,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._base = (base_url or DEFAULT_WARHAMMER40K_BASE).rstrip("/")
        self._timeout = timeout or _REQUEST_TIMEOUT
        self._max_attempts = max(1, max_attempts)
        self._retry_delay = max(0.0, retry_delay)
        self._names = name_resolver or default_warhammer40k_name_resolver()
        self._session = session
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
        for keyword in MATCH_KEYWORDS:
            if keyword in lower:
                return True
        return False

    async def search(self, query: str, *, kinds: Sequence[str] | None = None) -> CatalogEntry | None:
        needle = (query or "").strip()
        if not needle:
            return None
        type_order = tuple(kinds) if kinds else _DEFAULT_KINDS
        if not any(_normalize_kind(kind) for kind in type_order):
            return None

        if _looks_like_id(needle):
            return await self.get("units", needle)

        index = await self._list_datasheets()
        if self._last_transport_error and not index:
            return None
        if not index:
            return None

        candidates = self._names.candidates(needle)
        for candidate in candidates:
            match = _best_index_match(candidate, index) or _best_index_match(needle, index)
            if match is None:
                continue
            entity_id = str(match.get("id") or "").strip()
            if not entity_id:
                continue
            entry = await self.get("units", entity_id)
            if entry is not None:
                return entry
            if self._last_transport_error:
                return None
        return None

    async def get(self, kind: str, entity_id: str) -> CatalogEntry | None:
        kind_key = _normalize_kind(kind) or "units"
        raw_id = (entity_id or "").strip()
        if not raw_id:
            return None
        if not _looks_like_id(raw_id):
            return await self.search(raw_id, kinds=(kind_key,))

        cache_key = f"units:{raw_id}"
        cached = self._cached_entry(cache_key)
        if cached is not None:
            return cached

        index = await self._list_datasheets()
        if self._last_transport_error and not index:
            return None
        row = next((item for item in index if str(item.get("id") or "") == raw_id), None)
        if row is None:
            return None
        entry = self._entry_from_row(row)
        self._entry_cache[cache_key] = (datetime.now(), entry)
        return entry

    async def list_primarchs(self) -> list[CatalogEntry]:
        """Wahapedia Primarch Epic Heroes only. Blurbs from datasheet legend; no portraits."""
        index = await self._list_datasheets()
        if not index:
            return []
        entries: list[CatalogEntry] = []
        seen: set[str] = set()
        for row in index:
            name = str(row.get("name") or "").strip()
            key = _primarch_name_key(name)
            if key not in PRIMARCH_NAME_KEYS:
                continue
            entity_id = str(row.get("id") or "").strip()
            if not entity_id or entity_id in seen:
                continue
            seen.add(entity_id)
            entries.append(self._entry_from_row(row))
        entries.sort(key=lambda item: fold_catalog_name(item.name))
        return entries

    def format_context(self, entry: CatalogEntry, *, as_of: str | None = None) -> str:
        return format_entry_context(
            entry,
            source_label=f"{self.display_name} ({entry.kind}; Wahapedia)",
            as_of=as_of,
        )

    def vision_hint(self, *, as_of: str | None = None) -> str:
        stamp = f", {as_of}" if as_of else ""
        return (
            f"[User is discussing {self.display_name} while sharing media{stamp}. "
            "Lean on 40k datasheet/unit context when the screenshot fits; "
            "say honestly if the image is unclear or unrelated.]"
        )

    async def _list_datasheets(self) -> list[dict[str, Any]]:
        now = datetime.now()
        if self._index_cache is not None:
            fetched_at, rows = self._index_cache
            if now - fetched_at < timedelta(seconds=_INDEX_CACHE_TTL_SECONDS):
                return list(rows)

        datasheet_text = await self._get_text("/Datasheets.csv", "datasheets")
        if not datasheet_text:
            if self._index_cache is not None:
                return list(self._index_cache[1])
            return []

        faction_text = await self._get_text("/Factions.csv", "factions")
        model_text = await self._get_text("/Datasheets_models.csv", "models")
        factions = {
            row.get("id", ""): row.get("name", "")
            for row in parse_wahapedia_csv(faction_text or "")
            if row.get("id")
        }
        models_by_id: dict[str, list[dict[str, str]]] = {}
        for model in parse_wahapedia_csv(model_text or ""):
            sheet_id = model.get("datasheet_id") or ""
            if sheet_id:
                models_by_id.setdefault(sheet_id, []).append(model)

        rows: list[dict[str, Any]] = []
        for sheet in parse_wahapedia_csv(datasheet_text):
            entity_id = sheet.get("id") or ""
            name = sheet.get("name") or ""
            if not entity_id or not name:
                continue
            if _truthy(sheet.get("virtual") or ""):
                continue
            faction_id = sheet.get("faction_id") or ""
            rows.append(
                {
                    "id": entity_id,
                    "name": name,
                    "faction_id": faction_id,
                    "faction": factions.get(faction_id, faction_id),
                    "role": sheet.get("role") or "",
                    "legend": sheet.get("legend") or "",
                    "loadout": sheet.get("loadout") or "",
                    "link": sheet.get("link") or "",
                    "models": models_by_id.get(entity_id, []),
                }
            )

        if rows:
            self._index_cache = (now, rows)
            return list(rows)
        if self._index_cache is not None:
            return list(self._index_cache[1])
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

    def _entry_from_row(self, row: dict[str, Any]) -> CatalogEntry:
        entity_id = str(row.get("id") or "").strip()
        name = str(row.get("name") or entity_id).strip()
        role = str(row.get("role") or "").strip()
        legend = strip_html(str(row.get("legend") or ""))
        loadout = strip_html(str(row.get("loadout") or ""))
        summary = _truncate(legend or loadout, 280)
        models = row.get("models") if isinstance(row.get("models"), list) else []
        primary = models[0] if models and isinstance(models[0], dict) else {}
        invuln = str(primary.get("inv_sv") or "").strip()
        if invuln and not invuln.endswith("+") and invuln.isdigit():
            invuln = f"{invuln}+"
        attributes = {
            "Faction": str(row.get("faction") or "").strip(),
            "Role": role,
            "Edition": "11th",
            "M": str(primary.get("M") or "").strip(),
            "T": str(primary.get("T") or "").strip(),
            "Sv": str(primary.get("Sv") or "").strip(),
            "W": str(primary.get("W") or "").strip(),
            "Ld": str(primary.get("Ld") or "").strip(),
            "OC": str(primary.get("OC") or "").strip(),
            "Invulnerable": invuln,
            "Loadout": _truncate(loadout, 180),
        }
        attributes = {key: value for key, value in attributes.items() if value}
        source_url = str(row.get("link") or "").strip() or (
            f"{self._base}/factions/{quote(str(row.get('faction') or 'unknown').lower().replace(' ', '-'))}"
        )
        return CatalogEntry(
            franchise_id=self.franchise_id,
            kind=_entry_kind(role),
            entity_id=entity_id,
            name=name,
            summary=summary,
            image_url=None,
            source_url=source_url,
            attributes=attributes,
        )

    async def _get_text(self, path: str, label: str) -> str | None:
        url = f"{self._base}{path}"
        self._last_transport_error = False
        for attempt in range(1, self._max_attempts + 1):
            try:
                async with session_scope(
                    self._session,
                    timeout=self._timeout,
                    headers=_CSV_HEADERS,
                    session_cls=aiohttp.ClientSession,
                ) as session:
                    async with session.get(url, headers=_CSV_HEADERS, **request_timeout_kwargs(self._session, self._timeout)) as response:
                        if response.status == 404:
                            return None
                        text = await response.text(encoding="utf-8", errors="replace")
                        if response.status == 200:
                            return text
                        if response.status >= 500 and attempt < self._max_attempts:
                            await asyncio.sleep(self._retry_delay)
                            continue
                        logger.warning("Warhammer 40k %s returned %s", label, response.status)
                        return None
            except Exception as exc:
                if attempt < self._max_attempts:
                    logger.info(
                        "Warhammer 40k %s error on attempt %s: %s",
                        label,
                        attempt,
                        type(exc).__name__,
                    )
                    await asyncio.sleep(self._retry_delay)
                    continue
                self._last_transport_error = True
                logger.warning("Warhammer 40k %s failed: %s", label, type(exc).__name__)
                return None
        return None


def _normalize_kind(kind: str) -> str | None:
    key = (kind or "").strip().lower()
    if key in {"units", "unit", "characters", "character", "datasheets", "datasheet"}:
        return "units"
    return None


def _looks_like_id(value: str) -> bool:
    return bool(re.fullmatch(r"\d{6,}", (value or "").strip()))


def _best_index_match(query: str, index: list[dict[str, Any]]) -> dict[str, Any] | None:
    needle = fold_catalog_name(query)
    compact_q = compact_catalog_name(query)
    if not needle and not compact_q:
        return None

    def name_of(item: dict[str, Any]) -> str:
        return str(item.get("name") or "").strip()

    for item in index:
        if fold_catalog_name(name_of(item)) == needle:
            return item
    for item in index:
        if compact_q and compact_catalog_name(name_of(item)) == compact_q:
            return item

    token_hits: list[dict[str, Any]] = []
    for item in index:
        tokens = [part for part in re.split(r"[\s\-]+", fold_catalog_name(name_of(item))) if part]
        if needle and needle in tokens:
            token_hits.append(item)
        elif compact_q and any(compact_catalog_name(part) == compact_q for part in tokens):
            token_hits.append(item)
    unique_token = _unique_by_name(token_hits)
    if unique_token is not None:
        return unique_token

    substring_hits: list[dict[str, Any]] = []
    for item in index:
        name = fold_catalog_name(name_of(item))
        if needle and (needle in name or name in needle):
            substring_hits.append(item)
    return _unique_by_name(substring_hits) or (substring_hits[0] if len(substring_hits) == 1 else None)


def _unique_by_name(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not rows:
        return None
    names = {fold_catalog_name(str(item.get("name") or "")) for item in rows}
    if len(names) == 1:
        return rows[0]
    return None
