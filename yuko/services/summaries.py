"""Summarize older chat lines so later prompts stay small."""

from __future__ import annotations

import logging

from yuko.agents.summarize import ChatSummarizer
from yuko.domain.memory import Message, SummaryKind
from yuko.repositories.messages import MessageRepository
from yuko.repositories.summaries import SummaryRepository
from yuko.repositories.users import UserRepository

logger = logging.getLogger(__name__)

SUMMARY_THRESHOLD = 80
RECENT_WINDOW = 30
USER_EPISODE_MIN = 5
EXPIRING_SUMMARY_MIN = 5


def format_lines(rows: list[Message]) -> list[str]:
    return [f"{row.role}:{row.user_id}: {row.content}" for row in rows if row.content]


def covered(message_id: int, ranges: list[tuple[int, int]]) -> bool:
    return any(start <= message_id <= end for start, end in ranges)


class SummaryService:
    def __init__(
        self,
        messages: MessageRepository,
        summaries: SummaryRepository,
        summarizer: ChatSummarizer,
        users: UserRepository | None = None,
    ) -> None:
        self._messages = messages
        self._summaries = summaries
        self._summarizer = summarizer
        self._users = users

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
            )
        return True

    async def summarize_topic(self, chat_id: int, thread_id: int) -> bool:
        after_id = await self._summaries.latest_chat_to_id(chat_id, thread_id)
        rows = await self._messages.messages_after(chat_id, thread_id, after_id)
        if len(rows) < SUMMARY_THRESHOLD:
            return False
        older = rows[:-RECENT_WINDOW]
        if not older:
            return False
        return await self._write(chat_id, thread_id, older)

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
        """Write one summary for an expiring batch that is not already covered."""
        if len(rows) < EXPIRING_SUMMARY_MIN:
            return
        chat_id = rows[0].chat_id
        thread_id = rows[0].thread_id
        ranges = await self._summaries.ranges_for_topic(chat_id, thread_id)
        pending = [row for row in rows if not covered(row.id, ranges)]
        if len(pending) < EXPIRING_SUMMARY_MIN:
            return
        await self._write(chat_id, thread_id, pending)
