"""Notice repeated honest gaps and post short Ukrainian notes to the feedback chat.

This job does not change code, prompt rules, or deploy. Notes name the gap
type and a count. They do not copy chat logs, private facts, tokens, or user ids.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone

from yuko.domain.gap import (
    NOTE_COOLDOWN_HOURS,
    REPEAT_THRESHOLD,
    WINDOW_DAYS,
    FeedbackNote,
    GapKind,
    draft_gap_note,
    looks_like_capability_ask,
)
from yuko.domain.steam import SteamNewsFeed
from yuko.repositories.gaps import GapRepository
from yuko.repositories.users import UserRepository
from yuko.settings import ConfigLoader

logger = logging.getLogger(__name__)

GapSender = Callable[[FeedbackNote], Awaitable[None]]


class GapNoteService:
    def __init__(
        self,
        gaps: GapRepository,
        users: UserRepository,
        config: ConfigLoader,
        *,
        threshold: int = REPEAT_THRESHOLD,
        window_days: int = WINDOW_DAYS,
        cooldown: timedelta = timedelta(hours=NOTE_COOLDOWN_HOURS),
    ) -> None:
        self._gaps = gaps
        self._users = users
        self._config = config
        self._threshold = threshold
        self._window = timedelta(days=window_days)
        self._window_days = window_days
        self._cooldown = cooldown
        self._sender: GapSender | None = None

    def set_sender(self, sender: GapSender) -> None:
        self._sender = sender

    def destination_chat_id(self) -> int | None:
        """Feedback chat only. Never the moderation Support chat."""
        chat_id = self._config.feedback_chat_id
        if chat_id is None:
            return None
        if chat_id == self._config.moderation_chat_id:
            return None
        return chat_id

    async def record(self, kind: GapKind, *, user_id: int, chat_id: int) -> FeedbackNote | None:
        if await self._opted_out(user_id):
            return None
        try:
            await self._gaps.add_signal(kind=kind, user_id=user_id, chat_id=chat_id)
        except Exception:
            logger.warning("Could not record gap signal %s", kind.value)
            return None
        return await self.publish_kind(kind)

    async def record_capability_ask(self, text: str, *, user_id: int, chat_id: int) -> FeedbackNote | None:
        if not looks_like_capability_ask(text):
            return None
        return await self.record(GapKind.CAPABILITY_ASK, user_id=user_id, chat_id=chat_id)

    async def record_steam_news(
        self,
        feed: SteamNewsFeed,
        *,
        language: str,
        user_id: int,
        chat_id: int,
    ) -> FeedbackNote | None:
        if feed.missed:
            return await self.record(GapKind.STEAM_MISS, user_id=user_id, chat_id=chat_id)
        if feed.english_only and (language or "").strip().lower() != "en":
            return await self.record(GapKind.ENGLISH_ONLY_NEWS, user_id=user_id, chat_id=chat_id)
        return None

    async def publish_due(self) -> list[FeedbackNote]:
        notes: list[FeedbackNote] = []
        for kind in GapKind:
            note = await self.publish_kind(kind)
            if note is not None:
                notes.append(note)
        return notes

    async def publish_kind(self, kind: GapKind) -> FeedbackNote | None:
        note = await self.draft_kind(kind)
        if note is None:
            return None
        sent = await self._deliver(note)
        if not sent:
            return None
        try:
            await self._gaps.mark_posted(kind, within=self._window)
        except Exception:
            logger.warning("Could not mark gap signals posted for %s", kind.value)
        return note

    async def draft_kind(self, kind: GapKind) -> FeedbackNote | None:
        destination = self.destination_chat_id()
        if destination is None:
            return None
        try:
            count = await self._gaps.count_open(kind, within=self._window)
        except Exception:
            logger.warning("Could not count gap signals %s", kind.value)
            return None
        if count < self._threshold:
            return None
        if await self._recently_posted(kind):
            return None
        text = draft_gap_note(kind=kind, count=count, days=self._window_days)
        return FeedbackNote(chat_id=destination, text=text, kind=kind, count=count)

    async def _recently_posted(self, kind: GapKind) -> bool:
        try:
            posted = await self._gaps.last_posted_at(kind)
        except Exception:
            logger.warning("Could not read last gap note time for %s", kind.value)
            return False
        if posted is None:
            return False
        stamp = posted if posted.tzinfo is not None else posted.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - stamp < self._cooldown

    async def _deliver(self, note: FeedbackNote) -> bool:
        if self._sender is None:
            return True
        try:
            await self._sender(note)
        except Exception:
            logger.info("Gap note send failed")
            return False
        return True

    async def _opted_out(self, user_id: int) -> bool:
        user = await self._users.get(user_id)
        return bool(user and user.opted_out)
