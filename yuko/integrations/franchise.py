"""Reusable franchise / game catalog protocols and a small registry.

Providers (Genshin, Warhammer 40k, Honkai: Star Rail, optionally anime) implement FranchiseCatalog.
Turn tooling asks the registry — it does not hard-code one API.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from typing import Protocol

from yuko.domain.franchise import CatalogEntry

logger = logging.getLogger(__name__)

# Strip common vision / ask phrasing so leftover text can be a search query.
_QUERY_NOISE = re.compile(
    r"\b("
    r"yuko|юко|yoko|youko|"
    r"what(?:'s| is| are)?|who(?:'s| is)?|tell me about|look up|search|"
    r"опиши|що|хто|розкажи|пошукай|знайди|"
    r"такий|така|такі|таке|мені|про|"
    r"this|that|the|a|an|about|on|in|photo|image|picture|screenshot|"
    r"фото|фотці|картинці|скрін|скриншот"
    r")\b",
    re.IGNORECASE,
)


class FranchiseCatalog(Protocol):
    """Static (or otherwise) lookup for one franchise / game."""

    @property
    def franchise_id(self) -> str: ...

    @property
    def display_name(self) -> str: ...

    def matches(self, text: str) -> bool:
        """True when the user text is about this franchise."""
        ...

    async def search(self, query: str, *, kinds: Sequence[str] | None = None) -> CatalogEntry | None: ...

    async def get(self, kind: str, entity_id: str) -> CatalogEntry | None: ...

    def format_context(self, entry: CatalogEntry, *, as_of: str | None = None) -> str: ...


class FallbackFranchiseCatalog:
    """Try franchise providers in order; move on when search/get misses or raises.

    Use when one franchise has multiple hosts (working primary + fail-fast secondary).
    Identity (franchise_id / display_name / matches / vision_hint) comes from the first provider.
    """

    def __init__(self, providers: Sequence[FranchiseCatalog]) -> None:
        if not providers:
            raise ValueError("FallbackFranchiseCatalog needs at least one provider")
        self._providers = list(providers)

    @property
    def providers(self) -> tuple[FranchiseCatalog, ...]:
        return tuple(self._providers)

    @property
    def franchise_id(self) -> str:
        return self._providers[0].franchise_id

    @property
    def display_name(self) -> str:
        return self._providers[0].display_name

    def matches(self, text: str) -> bool:
        return self._providers[0].matches(text)

    async def search(self, query: str, *, kinds: Sequence[str] | None = None) -> CatalogEntry | None:
        for provider in self._providers:
            try:
                hit = await provider.search(query, kinds=kinds)
            except Exception as exc:
                logger.info(
                    "Franchise search fallback: %s failed (%s)",
                    type(provider).__name__,
                    type(exc).__name__,
                )
                continue
            if hit is not None:
                return hit
        return None

    async def get(self, kind: str, entity_id: str) -> CatalogEntry | None:
        for provider in self._providers:
            try:
                hit = await provider.get(kind, entity_id)
            except Exception as exc:
                logger.info(
                    "Franchise get fallback: %s failed (%s)",
                    type(provider).__name__,
                    type(exc).__name__,
                )
                continue
            if hit is not None:
                return hit
        return None

    def format_context(self, entry: CatalogEntry, *, as_of: str | None = None) -> str:
        return self._providers[0].format_context(entry, as_of=as_of)

    def vision_hint(self, *, as_of: str | None = None) -> str:
        hint = getattr(self._providers[0], "vision_hint", None)
        if callable(hint):
            return hint(as_of=as_of)
        stamp = f", {as_of}" if as_of else ""
        return f"[User is discussing {self.display_name} while sharing media{stamp}.]"


class CatalogRegistry:
    """Ordered collection of franchise catalogs. First match wins for search."""

    def __init__(self, catalogs: Sequence[FranchiseCatalog] = ()) -> None:
        self._catalogs: list[FranchiseCatalog] = list(catalogs)

    def __bool__(self) -> bool:
        return bool(self._catalogs)

    def __iter__(self):
        return iter(self._catalogs)

    def all(self) -> tuple[FranchiseCatalog, ...]:
        return tuple(self._catalogs)

    def get(self, franchise_id: str) -> FranchiseCatalog | None:
        needle = franchise_id.strip().lower()
        for catalog in self._catalogs:
            if catalog.franchise_id.lower() == needle:
                return catalog
        return None

    def matching(self, text: str) -> tuple[FranchiseCatalog, ...]:
        return tuple(catalog for catalog in self._catalogs if catalog.matches(text))

    async def search(
        self,
        query: str,
        *,
        text_hint: str = "",
        kinds: Sequence[str] | None = None,
    ) -> CatalogEntry | None:
        needle = (query or "").strip()
        if not needle:
            return None
        preferred = self.matching(text_hint) if text_hint else ()
        ordered: list[FranchiseCatalog] = list(preferred)
        for catalog in self._catalogs:
            if catalog not in ordered:
                ordered.append(catalog)
        for catalog in ordered:
            hit = await catalog.search(needle, kinds=kinds)
            if hit is not None:
                return hit
        return None


def format_entry_context(entry: CatalogEntry, *, source_label: str, as_of: str | None = None) -> str:
    """Shared prompt block shape for any franchise entry."""
    header = f"[Live {source_label} data"
    if as_of:
        header += f", {as_of}"
    header += "]"
    lines = [
        header,
        f"Kind: {entry.kind}",
        f"Name: {entry.name}",
    ]
    for key, value in entry.attributes.items():
        if value:
            lines.append(f"{key}: {value}")
    if entry.summary:
        lines.append(f"Summary: {entry.summary}")
    if entry.source_url:
        lines.append(f"URL: {entry.source_url}")
    if entry.image_url:
        lines.append(f"Image: {entry.image_url}")
    return ensure_franchise_image_note("\n".join(lines), entry)


_IMAGE_AVAILABLE_NOTE = (
    "Official character image is available. "
    "Telegram will attach it when the user asked for a photo/art — "
    "do not say you cannot send images; wiki/Fandom links are optional extras only."
)
_IMAGE_MISSING_NOTE = (
    "No direct image URL in catalog media; say so honestly if asked for a photo."
)


def ensure_franchise_image_note(
    block: str,
    entry: CatalogEntry,
    *,
    photo_ask: bool = False,
) -> str:
    """Append attach/miss guidance so custom format_context implementations stay honest.

    When ``photo_ask`` is false, only reinforce an available Image URL (no “missing photo”
    nag on ordinary lore asks).
    """
    text = (block or "").rstrip()
    if entry.image_url:
        if "Image:" not in text:
            text = f"{text}\nImage: {entry.image_url}"
        if _IMAGE_AVAILABLE_NOTE not in text:
            text = f"{text}\n{_IMAGE_AVAILABLE_NOTE}"
        return text
    if photo_ask and _IMAGE_MISSING_NOTE not in text:
        text = f"{text}\n{_IMAGE_MISSING_NOTE}"
    return text


def extract_catalog_query(text: str, *, franchise_keywords: Sequence[str] = ()) -> str | None:
    """Best-effort leftover query after stripping franchise and vision noise."""
    lower = " ".join((text or "").lower().split())
    if not lower:
        return None
    cleaned = lower
    for keyword in franchise_keywords:
        cleaned = cleaned.replace(keyword.lower(), " ")
    cleaned = _QUERY_NOISE.sub(" ", cleaned)
    cleaned = re.sub(r"[?!.,:;\"'`]+", " ", cleaned)
    cleaned = " ".join(cleaned.split()).strip()
    if len(cleaned) < 2:
        return None
    return cleaned


def slugify_entity(value: str) -> str:
    """Catalog-style id: lowercase, spaces → hyphens, drop punctuation."""
    text = (value or "").strip().lower()
    text = text.replace("'", "").replace("'", "")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")
