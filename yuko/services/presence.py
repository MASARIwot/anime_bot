"""Who Yuko is talking with right now, kept in process memory.

A presence window opens when she answers a person who addressed her directly
(reply, mention, name, directed ask). For a short while that person's short,
nameless follow-ups («а чому?», «а щось коротше?») still count as addressed to
her, up to a small number of follow-ups. A new direct address starts over.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

PRESENCE_WINDOW = timedelta(minutes=2)
PRESENCE_MAX_FOLLOW_UPS = 3

_Key = tuple[int, int, int]


@dataclass(slots=True)
class _Window:
    last_reply: datetime
    follow_ups: int = 0


class ConversationPresence:
    """Per chat, thread, and person presence window."""

    def __init__(
        self,
        *,
        window: timedelta = PRESENCE_WINDOW,
        max_follow_ups: int = PRESENCE_MAX_FOLLOW_UPS,
    ) -> None:
        self._window = window
        self._max_follow_ups = max_follow_ups
        self._open: dict[_Key, _Window] = {}

    def open(self, chat_id: int, thread_id: int, user_id: int, *, now: datetime | None = None) -> None:
        """She answered a direct address: start a fresh window."""
        self._open[(chat_id, thread_id, user_id)] = _Window(last_reply=now or datetime.now())

    def note_follow_up(self, chat_id: int, thread_id: int, user_id: int, *, now: datetime | None = None) -> None:
        """She answered a follow-up: spend one follow-up and keep the window warm."""
        window = self._open.get((chat_id, thread_id, user_id))
        if window is None:
            return
        window.follow_ups += 1
        window.last_reply = now or datetime.now()

    def is_open(self, chat_id: int, thread_id: int, user_id: int, *, now: datetime | None = None) -> bool:
        key = (chat_id, thread_id, user_id)
        window = self._open.get(key)
        if window is None:
            return False
        current = now or datetime.now()
        if current - window.last_reply > self._window or window.follow_ups >= self._max_follow_ups:
            del self._open[key]
            return False
        return True
