"""Reusable franchise / game catalog protocols and a small registry.

Providers (Genshin, future games, optionally anime) implement FranchiseCatalog.
Turn tooling asks the registry — it does not hard-code one API.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Protocol

from yuko.domain.franchise import CatalogEntry

# Strip common vision / ask phrasing so leftover text can be a search query.
_QUERY_NOISE = re.compile(
    r"\b("
    r"yuko|юко|yoko|youko|"
    r"what(?:'s| is| are)?|who(?:'s| is)?|tell me about|look up|search|"
    r"опиши|що|хто|розкажи|пошукай|знайди|"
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
    return "\n".join(lines)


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
    """genshin.dev-style id: lowercase, spaces → hyphens, drop punctuation."""
    text = (value or "").strip().lower()
    text = text.replace("'", "").replace("'", "")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")
