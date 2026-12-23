"""In-process busy gate for catalog browse callbacks.

While one Далі / Меню / name pick is in flight for a chat session, further
taps should toast and skip delivery so users do not get a train of photos.

A tap records an arrival ticket *before* any await. Hold succeeds only when
the session is free **and** the ticket epoch still matches: a tap that
started while another catalog action was in flight is rejected even if it
reaches hold after that action released. Not Redis: single-process UX only,
same rationale as ``CatalogBrowseCache``.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CatalogBrowseBusyKey:
    """Identity for one in-flight catalog browse callback."""

    chat_id: int
    thread_id: int = 0
    message_id: int | None = None


@dataclass(frozen=True, slots=True)
class CatalogBrowseBusyTicket:
    """Arrival snapshot taken before catalog I/O. Stale after a later release."""

    key: CatalogBrowseBusyKey
    epoch: int


class CatalogBrowseBusyLock:
    """Non-blocking try/acquire gate. Injected; never a module global."""

    def __init__(self) -> None:
        self._busy: set[CatalogBrowseBusyKey] = set()
        self._epochs: dict[CatalogBrowseBusyKey, int] = {}

    def _epoch(self, key: CatalogBrowseBusyKey) -> int:
        return self._epochs.get(key, 0)

    def arrive(self, key: CatalogBrowseBusyKey) -> CatalogBrowseBusyTicket:
        """Snapshot the session epoch before the caller awaits."""
        return CatalogBrowseBusyTicket(key=key, epoch=self._epoch(key))

    def try_acquire(self, key: CatalogBrowseBusyKey) -> bool:
        if key in self._busy:
            return False
        self._busy.add(key)
        return True

    def release(self, key: CatalogBrowseBusyKey) -> None:
        if key not in self._busy:
            return
        self._busy.discard(key)
        self._epochs[key] = self._epoch(key) + 1

    def is_busy(self, key: CatalogBrowseBusyKey) -> bool:
        return key in self._busy

    def hold(
        self,
        key: CatalogBrowseBusyKey,
        ticket: CatalogBrowseBusyTicket | None = None,
    ) -> CatalogBrowseBusyHold | None:
        """Acquire and return a release handle, or ``None`` when busy or stale."""
        if ticket is not None and (
            ticket.key != key or ticket.epoch != self._epoch(key)
        ):
            return None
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
