"""Anime lookup protocol and optional provider fallback. No Telegram types.

The live rewrite uses AniList as the sole ``AnimeLookup``. ``FallbackAnimeLookup``
stays available if a second provider is wired later.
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
