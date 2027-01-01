"""Anime lookup protocol and optional provider fallback. No Telegram types.

The live rewrite asks Mikai first and keeps AniList as the fallback.
``FallbackAnimeLookup`` tries each provider in order.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any, Protocol

logger = logging.getLogger(__name__)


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

    def mentions_primary_team(self, text: str) -> bool:
        for provider in self._providers:
            check = getattr(provider, "mentions_primary_team", None)
            if callable(check) and check(text):
                return True
        return False

    def is_primary_team_only(self, text: str) -> bool:
        for provider in self._providers:
            check = getattr(provider, "is_primary_team_only", None)
            if callable(check) and check(text):
                return True
        return False

    def catalog_query(self, query: str) -> str:
        for provider in self._providers:
            strip = getattr(provider, "catalog_query", None)
            if callable(strip):
                return str(strip(query) or "")
        return query

    async def primary_team_context(self, title_query: str | None = None) -> str | None:
        for provider in self._providers:
            fetch = getattr(provider, "primary_team_context", None)
            if not callable(fetch):
                continue
            try:
                block = await fetch(title_query)
            except Exception as exc:
                logger.info(
                    "Anime team fallback: %s failed (%s)",
                    type(provider).__name__,
                    type(exc).__name__,
                )
                continue
            if block:
                return block
        return None

    async def team_works_snapshot(self, title_query: str | None = None) -> dict[str, Any] | None:
        return await self._first_provider_result("team_works_snapshot", title_query)

    async def latest_team_releases(self, limit: int = 8) -> list[dict[str, Any]]:
        rows = await self._first_provider_result("latest_team_releases", limit)
        return rows if isinstance(rows, list) else []

    async def latest_ukrainian_releases(self, limit: int = 8) -> list[dict[str, Any]]:
        rows = await self._first_provider_result("latest_ukrainian_releases", limit)
        return rows if isinstance(rows, list) else []

    async def _first_provider_result(self, name: str, *args: Any) -> Any:
        for provider in self._providers:
            fetch = getattr(provider, name, None)
            if not callable(fetch):
                continue
            try:
                result = await fetch(*args)
            except Exception as exc:
                logger.info(
                    "Anime %s fallback: %s failed (%s)",
                    name,
                    type(provider).__name__,
                    type(exc).__name__,
                )
                continue
            if result:
                return result
        return None
