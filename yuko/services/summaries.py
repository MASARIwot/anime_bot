"""Remember important discussions so later turns can use them."""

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
from yuko.domain.group_talk import GroupTalkMemoryPolicy
from yuko.domain.memory import Message, Summary, SummaryKind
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


def overlaps(summary: Summary, rows: list[Message]) -> bool:
    if not rows or summary.from_message_id is None or summary.to_message_id is None:
        return False
    return summary.from_message_id <= rows[-1].id and summary.to_message_id >= rows[0].id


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
        group_talks: GroupTalkMemoryPolicy | None = None,
    ) -> None:
        self._messages = messages
        self._summaries = summaries
        self._summarizer = summarizer
        self._users = users
        self._embedder = embedder
        self._clock = clock or _utc_now
        self._group_talks = group_talks or GroupTalkMemoryPolicy()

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

    async def _summarize_text(self, rows: list[Message]) -> str | None:
        visible = await self._visible(rows)
        lines = format_lines(visible)
        if not lines or not rows:
            return None
        try:
            text = (await self._summarizer.summarize(lines)).strip()
        except Exception as exc:
            logger.warning("Summary generation failed: %s", type(exc).__name__)
            return None
        if not text:
            text = " ".join(lines)[:500]
        return text[:2000]

    async def _write_user_episodes(
        self, chat_id: int, thread_id: int, rows: list[Message]
    ) -> None:
        visible = await self._visible(rows)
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

    async def _write(self, chat_id: int, thread_id: int, rows: list[Message]) -> bool:
        text = await self._summarize_text(rows)
        if text is None:
            return False
        await self._summaries.add(
            chat_id=chat_id,
            thread_id=thread_id,
            kind=SummaryKind.CHAT,
            summary=text,
            from_message_id=rows[0].id,
            to_message_id=rows[-1].id,
            embedding=await self._embed(text),
        )
        await self._write_user_episodes(chat_id, thread_id, rows)
        return True

    async def _upsert_open(
        self,
        chat_id: int,
        thread_id: int,
        rows: list[Message],
        current: Summary | None,
    ) -> bool:
        if current is not None and current.to_message_id == rows[-1].id:
            return False
        text = await self._summarize_text(rows)
        if text is None:
            return False
        embedding = await self._embed(text)
        if current is not None:
            updated = await self._summaries.replace(
                current.id,
                summary=text,
                kind=SummaryKind.CHAT_OPEN,
                from_message_id=rows[0].id,
                to_message_id=rows[-1].id,
                embedding=embedding,
            )
            return updated is not None
        await self._summaries.add(
            chat_id=chat_id,
            thread_id=thread_id,
            kind=SummaryKind.CHAT_OPEN,
            summary=text,
            from_message_id=rows[0].id,
            to_message_id=rows[-1].id,
            embedding=embedding,
        )
        return True

    async def _finalize_open(
        self,
        chat_id: int,
        thread_id: int,
        rows: list[Message],
        current: Summary,
    ) -> bool:
        text = await self._summarize_text(rows)
        if text is None:
            return False
        updated = await self._summaries.replace(
            current.id,
            summary=text,
            kind=SummaryKind.CHAT,
            from_message_id=rows[0].id,
            to_message_id=rows[-1].id,
            embedding=await self._embed(text),
        )
        if updated is None:
            return False
        await self._write_user_episodes(chat_id, thread_id, rows)
        return True

    def _quiet(self, rows: list[Message]) -> bool:
        if not rows:
            return False
        return self._clock() - _aware(rows[-1].created_at) >= QUIET_AFTER

    async def _live_floor(self, chat_id: int, thread_id: int) -> int | None:
        recent = await self._messages.recent_in_thread(chat_id, thread_id, RECENT_WINDOW)
        if len(recent) < RECENT_WINDOW:
            return None
        return min(row.id for row in recent)

    def _segment_open(
        self,
        segment: list[Message],
        *,
        last: bool,
        quiet: bool,
        live_floor: int | None,
    ) -> bool:
        if not last or quiet or not segment:
            return False
        if live_floor is None:
            return True
        return segment[-1].id >= live_floor

    async def summarize_topic(self, chat_id: int, thread_id: int) -> bool:
        closed_to = await self._summaries.latest_chat_to_id(chat_id, thread_id)
        open_summary = await self._summaries.latest_open_chat(chat_id, thread_id)
        after_id = closed_to
        if open_summary is not None and open_summary.from_message_id is not None:
            after_id = min(closed_to, max(open_summary.from_message_id - 1, 0))
        rows = await self._messages.messages_after(chat_id, thread_id, after_id)
        rows = [row for row in rows if row.id > closed_to]
        if not rows:
            return False
        quiet = self._quiet(rows)
        live_floor = await self._live_floor(chat_id, thread_id)
        wrote = False
        segments = split_discussions(rows)
        for index, segment in enumerate(segments):
            last = index == len(segments) - 1
            current_open = (
                open_summary if open_summary is not None and overlaps(open_summary, segment) else None
            )
            if self._segment_open(segment, last=last, quiet=quiet, live_floor=live_floor):
                if self._group_talks.is_memorable(segment, chat_id=chat_id):
                    if await self._upsert_open(chat_id, thread_id, segment, current_open):
                        wrote = True
                        open_summary = await self._summaries.latest_open_chat(chat_id, thread_id)
                elif live_floor is not None:
                    prefix = [row for row in segment if row.id < live_floor]
                    if prefix and is_important_discussion(prefix):
                        if await self._write(chat_id, thread_id, prefix):
                            wrote = True
                continue
            if current_open is not None:
                if is_important_discussion(segment) or self._group_talks.is_memorable(
                    segment, chat_id=chat_id
                ):
                    if await self._finalize_open(chat_id, thread_id, segment, current_open):
                        wrote = True
                        open_summary = None
                else:
                    await self._summaries.delete_open_chat(chat_id, thread_id)
                    open_summary = None
                continue
            if not is_important_discussion(segment):
                continue
            closed_segment = segment
            if live_floor is not None and not quiet:
                closed_segment = [row for row in segment if row.id < live_floor]
            if not closed_segment or not is_important_discussion(closed_segment):
                continue
            if await self._write(chat_id, thread_id, closed_segment):
                wrote = True
        if quiet:
            await self._summaries.delete_open_chat(chat_id, thread_id)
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
        open_summary = await self._summaries.latest_open_chat(chat_id, thread_id)
        if open_summary is not None:
            await self._summaries.replace(
                open_summary.id,
                summary=open_summary.summary,
                kind=SummaryKind.CHAT,
                from_message_id=open_summary.from_message_id,
                to_message_id=open_summary.to_message_id,
                embedding=open_summary.embedding,
            )
        ranges = await self._summaries.ranges_for_topic(chat_id, thread_id)
        pending = [row for row in rows if not covered(row.id, ranges)]
        if len(pending) < EXPIRING_SUMMARY_MIN:
            return
        for segment in split_discussions(pending):
            if is_important_discussion(segment):
                await self._write(chat_id, thread_id, segment)
