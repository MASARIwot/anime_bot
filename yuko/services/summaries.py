"""Remember important closed discussions so later turns can use them."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Protocol

from yuko.agents.summarize import ChatSummarizer
from yuko.domain.discussion import (
    is_important_discussion,
    split_discussions,
)
from yuko.domain.memory import Message, SummaryKind
from yuko.repositories.messages import MessageRepository
from yuko.repositories.summaries import SummaryRepository
from yuko.repositories.users import UserRepository

logger = logging.getLogger(__name__)

RECENT_WINDOW = 30
USER_EPISODE_MIN = 5
EXPIRING_SUMMARY_MIN = 4
QUIET_AFTER = timedelta(minutes=10)


class SummaryEmbedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


def format_lines(rows: list[Message]) -> list[str]:
    return [f"{row.role}:{row.user_id}: {row.content}" for row in rows if row.content]


def covered(message_id: int, ranges: list[tuple[int, int]]) -> bool:
    return any(start <= message_id <= end for start, end in ranges)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class SummaryService:
    def __init__(
        self,
        messages: MessageRepository,
        summaries: SummaryRepository,
        summarizer: ChatSummarizer,
        users: UserRepository | None = None,
        embedder: SummaryEmbedder | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._messages = messages
        self._summaries = summaries
        self._summarizer = summarizer
        self._users = users
        self._embedder = embedder
        self._clock = clock or _utc_now

    async def _visible(self, rows: list[Message]) -> list[Message]:
        if self._users is None:
            return rows
        kept: list[Message] = []
        opted: dict[int, bool] = {}
        for row in rows:
            if row.role != "user":
                kept.append(row)
                continue
            if row.user_id not in opted:
                author = await self._users.get(row.user_id)
                opted[row.user_id] = bool(author and author.opted_out)
            if not opted[row.user_id]:
                kept.append(row)
        return kept

    async def _embed(self, text: str) -> list[float] | None:
        if self._embedder is None or not text.strip():
            return None
        try:
            vectors = await self._embedder.embed([text])
        except Exception as exc:
            logger.warning("Summary embedding failed: %s", type(exc).__name__)
            return None
        if not vectors:
            return None
        return vectors[0]

    async def _write(self, chat_id: int, thread_id: int, rows: list[Message]) -> bool:
        visible = await self._visible(rows)
        lines = format_lines(visible)
        if not lines or not rows:
            return False
        try:
            text = (await self._summarizer.summarize(lines)).strip()
        except Exception as exc:
            logger.warning("Summary generation failed: %s", type(exc).__name__)
            return False
        if not text:
            text = " ".join(lines)[:500]
        await self._summaries.add(
            chat_id=chat_id,
            thread_id=thread_id,
            kind=SummaryKind.CHAT,
            summary=text[:2000],
            from_message_id=rows[0].id,
            to_message_id=rows[-1].id,
            embedding=await self._embed(text[:2000]),
        )
        by_user: dict[int, list[Message]] = {}
        for row in visible:
            if row.role == "user":
                by_user.setdefault(row.user_id, []).append(row)
        for user_id, user_rows in by_user.items():
            if len(user_rows) < USER_EPISODE_MIN:
                continue
            try:
                episode = (await self._summarizer.summarize(format_lines(user_rows))).strip()
            except Exception as exc:
                logger.warning("User summary generation failed: %s", type(exc).__name__)
                continue
            if not episode:
                continue
            await self._summaries.add(
                chat_id=chat_id,
                thread_id=thread_id,
                kind=SummaryKind.USER,
                summary=episode[:2000],
                user_id=user_id,
                from_message_id=user_rows[0].id,
                to_message_id=user_rows[-1].id,
                embedding=await self._embed(episode[:2000]),
            )
        return True

    def _quiet(self, rows: list[Message]) -> bool:
        if not rows:
            return False
        return self._clock() - _aware(rows[-1].created_at) >= QUIET_AFTER

    async def _closed_rows(self, chat_id: int, thread_id: int, rows: list[Message]) -> list[Message]:
        if self._quiet(rows):
            return rows
        recent = await self._messages.recent_in_thread(chat_id, thread_id, RECENT_WINDOW)
        if len(recent) < RECENT_WINDOW:
            return []
        oldest_live_id = min(row.id for row in recent)
        return [row for row in rows if row.id < oldest_live_id]

    async def summarize_topic(self, chat_id: int, thread_id: int) -> bool:
        after_id = await self._summaries.latest_chat_to_id(chat_id, thread_id)
        rows = await self._messages.messages_after(chat_id, thread_id, after_id)
        closed = await self._closed_rows(chat_id, thread_id, rows)
        wrote = False
        for segment in split_discussions(closed):
            if not is_important_discussion(segment):
                continue
            if await self._write(chat_id, thread_id, segment):
                wrote = True
        return wrote

    async def run(self) -> int:
        written = 0
        for chat_id, thread_id in await self._messages.topics_with_messages():
            try:
                if await self.summarize_topic(chat_id, thread_id):
                    written += 1
            except Exception as exc:
                logger.warning("Summary pass failed for a chat: %s", type(exc).__name__)
        return written

    async def summarize_expiring(self, rows: list[Message]) -> None:
        """Write summaries for important expiring discussions that are still uncovered."""
        if not rows:
            return
        chat_id = rows[0].chat_id
        thread_id = rows[0].thread_id
        ranges = await self._summaries.ranges_for_topic(chat_id, thread_id)
        pending = [row for row in rows if not covered(row.id, ranges)]
        if len(pending) < EXPIRING_SUMMARY_MIN:
            return
        for segment in split_discussions(pending):
            if is_important_discussion(segment):
                await self._write(chat_id, thread_id, segment)
