"""Ambiguous-name lookup: exact franchise name, then Steam, then a weaker franchise hit, then anime, then web.

Memory embeddings stay out of this path — they are for user prefs/facts only.
A partial catalog token (Hades → Hades Breaching Drill) must not hide an exact Steam title.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from yuko.domain.franchise import CatalogEntry
from yuko.domain.steam import SteamGame
from yuko.integrations.anime import AnimeLookup
from yuko.integrations.mikai import format_anime_evidence, localize_status
from yuko.integrations.franchise import (
    CatalogRegistry,
    ensure_franchise_image_note,
    extract_catalog_query,
    format_entry_context,
)
from yuko.integrations.steam import SteamLookup
from yuko.integrations.web_search import WebSearch, normalize_query

logger = logging.getLogger(__name__)

EntitySource = Literal["franchise", "steam", "anime", "web"]

# UA-first ask cues for “tell me about X” / unclear entity names.
ENTITY_ASK_HINTS: tuple[str, ...] = (
    "tell me about",
    "who is",
    "who was",
    "what is",
    "what are",
    "look up",
    "розкажи про",
    "розкажи мені про",
    "хто такий",
    "хто така",
    "хто такі",
    "що таке",
    "що за",
    "що це за",
    "опиши",
    "поясни хто",
    "поясни що",
)

_BOT_NOISE = re.compile(
    r"\b(yuko|юко|yoko|youko|юка|йоко)\b",
    re.IGNORECASE,
)
_NAME_FOLD_RE = re.compile(r"[^\w]+", re.UNICODE)


def _fold_entity_name(value: str) -> str:
    return " ".join(_NAME_FOLD_RE.sub(" ", (value or "").casefold()).split())


def _franchise_name_exact(query: str, entry: CatalogEntry | None) -> bool:
    """True when the catalog hit is the same name, not a longer token/substring match."""
    if entry is None:
        return False
    needle = _fold_entity_name(query)
    name = _fold_entity_name(entry.name)
    return bool(needle) and needle == name


@dataclass(frozen=True, slots=True)
class EntityLookupHit:
    """One solid result from the ambiguous-name chain."""

    source: EntitySource
    query: str
    context: str
    franchise_entry: CatalogEntry | None = None
    steam_game: SteamGame | None = None
    anime_hit: dict | None = None


class EntityLookupChain:
    """Try an exact franchise name, then Steam, then a weaker franchise hit, then anime, then web."""

    def __init__(
        self,
        *,
        catalogs: CatalogRegistry | None = None,
        steam: SteamLookup | None = None,
        anime: AnimeLookup | None = None,
        web: WebSearch | None = None,
    ) -> None:
        self._catalogs = catalogs
        self._steam = steam
        self._anime = anime
        self._web = web

    async def resolve(
        self,
        query: str,
        *,
        text_hint: str = "",
        today: str | None = None,
        language: str = "uk",
    ) -> EntityLookupHit | None:
        needle = (query or "").strip()
        if not needle:
            return None
        stamp = today or datetime.now().strftime("%B %Y")

        franchise = await self._try_franchise(needle, text_hint=text_hint, today=stamp)
        if franchise is not None and _franchise_name_exact(needle, franchise.franchise_entry):
            return franchise

        steam = await self._try_steam(needle, today=stamp, language=language)
        if steam is not None:
            return steam

        if franchise is not None:
            return franchise

        anime = await self._try_anime(needle, today=stamp, language=language)
        if anime is not None:
            return anime

        return await self._try_web(needle)

    async def _try_franchise(
        self,
        query: str,
        *,
        text_hint: str,
        today: str,
    ) -> EntityLookupHit | None:
        if not self._catalogs:
            return None
        try:
            entry = await self._catalogs.search(query, text_hint=text_hint)
        except Exception:
            logger.warning("Franchise catalog step failed for %r", query)
            return None
        if entry is None:
            return None
        catalog = self._catalogs.get(entry.franchise_id)
        if catalog is not None:
            block = catalog.format_context(entry, as_of=today)
        else:
            block = format_entry_context(entry, source_label=entry.franchise_id, as_of=today)
        block = ensure_franchise_image_note(block, entry)
        return EntityLookupHit(
            source="franchise",
            query=query,
            context=block,
            franchise_entry=entry,
        )

    async def _try_steam(
        self,
        query: str,
        *,
        today: str,
        language: str,
    ) -> EntityLookupHit | None:
        if self._steam is None:
            return None
        try:
            game = await self._steam.search(query, language=language)
        except Exception:
            logger.warning("Steam lookup step failed for %r", query)
            return None
        if game is None or not str(game.name or "").strip():
            return None
        block = self._steam.format_context(game, as_of=today, language=language)
        return EntityLookupHit(
            source="steam",
            query=query,
            context=block,
            steam_game=game,
        )

    async def _try_anime(
        self, query: str, *, today: str, language: str = "uk"
    ) -> EntityLookupHit | None:
        if self._anime is None:
            return None
        try:
            hit = await self._anime.search(query)
        except Exception:
            logger.warning("Anime lookup step failed for %r", query)
            return None
        if not hit or not str(hit.get("title") or "").strip():
            return None
        source = str(hit.get("source") or "anime API")
        has_poster = bool(hit.get("image_url"))
        poster_note = (
            "Official poster image is available. "
            "Set anime_image to this exact title so Telegram attaches the photo. "
            "Do not substitute Pinterest, Etsy, or shopping links for the poster."
            if has_poster
            else "No poster URL in live data."
        )
        block = (
            f"[Live anime data from {source}, {today}:]\n"
            f"Title: {hit.get('title')}\n"
            f"Score: {hit.get('score')} | Status: {localize_status(hit.get('status'), language)}\n"
            f"Synopsis: {hit.get('synopsis')}\n"
            f"URL: {hit.get('url')}\n"
            f"{format_anime_evidence(hit, language=language)}\n"
            f"{poster_note}"
        )
        return EntityLookupHit(
            source="anime",
            query=query,
            context=block,
            anime_hit=hit,
        )

    async def _try_web(self, query: str) -> EntityLookupHit | None:
        if self._web is None:
            return None
        try:
            block = await self._web.context(query)
        except Exception:
            logger.warning("Web search step failed for %r", query)
            return None
        if not is_solid_web_context(block):
            return None
        return EntityLookupHit(source="web", query=query, context=block)


def is_solid_web_context(block: str | None) -> bool:
    text = (block or "").strip()
    if not text:
        return False
    lower = text.lower()
    if "found no clear results" in lower:
        return False
    return "[live web results" in lower or "source:" in lower


def looks_like_entity_ask(text: str) -> bool:
    """True when the message looks like “tell me about X” / “розкажи про X”."""
    lower = " ".join((text or "").lower().split())
    if not lower:
        return False
    return any(hint in lower for hint in ENTITY_ASK_HINTS)


def extract_entity_query(text: str, *, franchise_keywords: tuple[str, ...] = ()) -> str | None:
    """Best-effort subject name for the ambiguous-name chain."""
    from_catalog = extract_catalog_query(text, franchise_keywords=franchise_keywords)
    if from_catalog:
        return from_catalog
    cleaned = _BOT_NOISE.sub(" ", text or "")
    cleaned = normalize_query(cleaned) or ""
    cleaned = " ".join(cleaned.split()).strip()
    if len(cleaned) < 2:
        return None
    # Drop leftover ask phrasing that normalize_query keeps (multi-word hints).
    for hint in sorted(ENTITY_ASK_HINTS, key=len, reverse=True):
        cleaned = cleaned.replace(hint, " ")
    cleaned = " ".join(cleaned.split()).strip()
    if len(cleaned) < 2:
        return None
    return cleaned
