"""Post one due reminder in the same chat and topic as a work item."""

from __future__ import annotations

import asyncio
import html
import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Protocol

from yuko.domain.chat import ChatStatus
from yuko.domain.work import OPEN_STATUSES, WorkItem, due_reminder_is_ready
from yuko.i18n import catalog
from yuko.repositories.chats import ChatRepository
from yuko.repositories.users import UserRepository
from yuko.repositories.work_items import WorkItemRepository

logger = logging.getLogger(__name__)

REMINDER_LIMIT = 8
_GONE = frozenset({ChatStatus.LEFT, ChatStatus.KICKED, "left", "kicked"})


class WorkReminderSender(Protocol):
    async def send_html(self, chat_id: int, thread_id: int, text: str) -> int: ...


def escape(value: str) -> str:
    return html.escape(value or "", quote=False)


class WorkReminderService:
    def __init__(
        self,
        items: WorkItemRepository,
        users: UserRepository,
        chats: ChatRepository,
        *,
        sender: WorkReminderSender | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._items = items
        self._users = users
        self._chats = chats
        self._sender = sender
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def set_sender(self, sender: WorkReminderSender) -> None:
        self._sender = sender

    async def run_due(self) -> list[int]:
        now = self._clock()
        sent: list[int] = []
        for item in await self._items.list_pending_reminders():
            if len(sent) >= REMINDER_LIMIT:
                break
            if not due_reminder_is_ready(item, now):
                continue
            if await self._chat_is_gone(item.chat_id):
                continue
            claimed = await self._items.claim_due_reminder(
                item.id,
                due_at=item.due_at,
                due_has_time=item.due_has_time,
            )
            if claimed is None or claimed.due_at is None:
                continue
            delivered = False
            send_started = False
            try:
                fresh = await self._items.get(claimed.id)
                if not self._still_sendable(fresh, claimed, now):
                    if fresh is not None and fresh.due_reminded_at is not None:
                        if (
                            fresh.status not in OPEN_STATUSES
                            or fresh.due_at != claimed.due_at
                            or fresh.due_has_time != claimed.due_has_time
                        ):
                            await self._items.release_due_reminder(fresh.id)
                    continue
                if self._sender is None:
                    raise RuntimeError("delivery unavailable")
                send_started = True
                await self._sender.send_html(
                    claimed.chat_id,
                    claimed.thread_id,
                    await self._render(claimed),
                )
                delivered = True
            except asyncio.CancelledError:
                if not send_started:
                    await self._items.release_due_reminder(claimed.id)
                raise
            except Exception as exc:
                logger.warning(
                    "Work reminder %s failed: %s",
                    claimed.id,
                    type(exc).__name__,
                )
                if not delivered:
                    await self._items.release_due_reminder(claimed.id)
                continue
            sent.append(claimed.id)
        return sent

    def _still_sendable(
        self,
        fresh: WorkItem | None,
        claimed: WorkItem,
        now: datetime,
    ) -> bool:
        if fresh is None or fresh.due_reminded_at is None:
            return False
        if fresh.status not in OPEN_STATUSES:
            return False
        if fresh.due_at != claimed.due_at or fresh.due_has_time != claimed.due_has_time:
            return False
        return due_reminder_is_ready(replace(fresh, due_reminded_at=None), now)

    async def _chat_is_gone(self, chat_id: int) -> bool:
        chat = await self._chats.get(chat_id)
        return chat is not None and chat.status in _GONE

    async def _render(self, item: WorkItem) -> str:
        language = await self._language(item)
        strings = catalog(language)
        title = escape(item.title)
        if item.assignee_user_id is None:
            return strings.TODO_REMINDER_UNASSIGNED.format(id=item.id, title=title)
        name = await self._assignee_name(item.assignee_user_id, language)
        mention = f'<a href="tg://user?id={item.assignee_user_id}">{escape(name)}</a>'
        return strings.TODO_REMINDER.format(id=item.id, title=title, name=mention)

    async def _language(self, item: WorkItem) -> str:
        chat = await self._chats.get(item.chat_id)
        if chat is None or chat.chat_type != "private":
            return "uk"
        user = await self._users.get(item.created_by)
        if user and user.preferred_language in {"uk", "en"}:
            return user.preferred_language
        return "uk"

    async def _assignee_name(self, user_id: int, language: str) -> str:
        strings = catalog(language)
        user = await self._users.get(user_id)
        if user and user.first_name:
            return user.first_name
        if user and user.username:
            return f"@{user.username}"
        return strings.TODO_SOMEONE
