"""In-process busy gate for catalog browse callbacks.

While one Далі / Меню / name pick is in flight for a chat session, further
taps should toast and skip delivery so users do not get a train of photos.

Per-chat by default; ``message_id`` narrows to the keyboard message (catalog
session) when the handler has one. Not Redis: single-process UX only, same
rationale as ``CatalogBrowseCache``.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CatalogBrowseBusyKey:
    """Identity for one in-flight catalog browse callback."""

    chat_id: int
    thread_id: int = 0
    message_id: int | None = None


class CatalogBrowseBusyLock:
    """Non-blocking try/acquire gate. Injected; never a module global."""

    def __init__(self) -> None:
        self._busy: set[CatalogBrowseBusyKey] = set()

    def try_acquire(self, key: CatalogBrowseBusyKey) -> bool:
        if key in self._busy:
            return False
        self._busy.add(key)
        return True

    def release(self, key: CatalogBrowseBusyKey) -> None:
        self._busy.discard(key)

    def is_busy(self, key: CatalogBrowseBusyKey) -> bool:
        return key in self._busy

    def hold(self, key: CatalogBrowseBusyKey) -> CatalogBrowseBusyHold | None:
        """Acquire and return a release handle, or ``None`` when already busy."""
        if not self.try_acquire(key):
            return None
        return CatalogBrowseBusyHold(key=key, lock=self)


@dataclass(slots=True)
class CatalogBrowseBusyHold:
    """Caller releases after Telegram delivery (success or error)."""

    key: CatalogBrowseBusyKey
    lock: CatalogBrowseBusyLock
    _released: bool = False

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        self.lock.release(self.key)

    def __enter__(self) -> CatalogBrowseBusyHold:
        return self

    def __exit__(self, *args: object) -> None:
        self.release()
