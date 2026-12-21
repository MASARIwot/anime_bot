"""In-process TTL cache for catalog browse menus and card sets.

Chat + catalog-set scoped so café sessions never leak across chats or kinds
(Genshin vs Primarchs). Language and thread are part of the key because cards
and pending-action buttons are localized / topic-scoped.

Redis is intentionally out of scope: this is a single-process UX reuse of an
already-built menu, not shared durable state. A process restart is a cold miss.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from yuko.domain.catalog_browse import CatalogBrowseSet
from yuko.domain.view import Screen

Clock = Callable[[], datetime]

DEFAULT_TTL = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class CatalogBrowseCacheKey:
    """Identity for one built browse session."""

    chat_id: int
    set_id: str
    language: str
    thread_id: int = 0


@dataclass(frozen=True, slots=True)
class CatalogBrowseCacheEntry:
    browse_set: CatalogBrowseSet
    menu: Screen | None
    expires_at: datetime


class CatalogBrowseCache:
    """Small chat-scoped TTL store for ``CatalogBrowseSet`` + optional menu ``Screen``."""

    def __init__(
        self,
        *,
        ttl: timedelta = DEFAULT_TTL,
        clock: Clock | None = None,
    ) -> None:
        self._ttl = ttl
        self._clock: Clock = clock or (lambda: datetime.now(timezone.utc))
        self._entries: dict[CatalogBrowseCacheKey, CatalogBrowseCacheEntry] = {}

    @property
    def ttl(self) -> timedelta:
        return self._ttl

    def get(self, key: CatalogBrowseCacheKey) -> CatalogBrowseCacheEntry | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        if entry.expires_at <= self._clock():
            self._entries.pop(key, None)
            return None
        return entry

    def get_set(self, key: CatalogBrowseCacheKey) -> CatalogBrowseSet | None:
        entry = self.get(key)
        return entry.browse_set if entry is not None else None

    def get_menu(self, key: CatalogBrowseCacheKey) -> Screen | None:
        entry = self.get(key)
        return entry.menu if entry is not None else None

    def put_set(
        self,
        key: CatalogBrowseCacheKey,
        browse_set: CatalogBrowseSet,
        *,
        menu: Screen | None = None,
    ) -> CatalogBrowseCacheEntry:
        """Store cards; keep an existing menu only when the set is unchanged."""
        existing = self._entries.get(key)
        keep_menu = menu
        if keep_menu is None and existing is not None and existing.browse_set == browse_set:
            keep_menu = existing.menu
        entry = CatalogBrowseCacheEntry(
            browse_set=browse_set,
            menu=keep_menu,
            expires_at=self._clock() + self._ttl,
        )
        self._entries[key] = entry
        return entry

    def put_menu(
        self,
        key: CatalogBrowseCacheKey,
        menu: Screen,
        *,
        browse_set: CatalogBrowseSet | None = None,
    ) -> CatalogBrowseCacheEntry | None:
        """Attach a built menu to an entry. Requires a set (argument or cached)."""
        existing = self.get(key)
        cards = browse_set if browse_set is not None else (
            existing.browse_set if existing is not None else None
        )
        if cards is None:
            return None
        entry = CatalogBrowseCacheEntry(
            browse_set=cards,
            menu=menu,
            expires_at=self._clock() + self._ttl,
        )
        self._entries[key] = entry
        return entry

    def invalidate(self, key: CatalogBrowseCacheKey) -> None:
        self._entries.pop(key, None)

    def invalidate_chat(self, chat_id: int) -> None:
        doomed = [key for key in self._entries if key.chat_id == chat_id]
        for key in doomed:
            self._entries.pop(key, None)

    def clear(self) -> None:
        self._entries.clear()

    def __len__(self) -> int:
        now = self._clock()
        return sum(1 for entry in self._entries.values() if entry.expires_at > now)
