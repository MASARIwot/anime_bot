"""Opt-out checks and confirmed deletion of one person's stored data."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from yuko.domain.user import User
from yuko.domain.view import Button, DeletionResult, Screen, TelegramCopy
from yuko.i18n import catalog
from yuko.repositories.chats import ChatRepository
from yuko.repositories.deletable import DeletableMessageRepository
from yuko.repositories.facts import FactRepository
from yuko.repositories.gaps import GapRepository
from yuko.repositories.messages import MessageRepository
from yuko.repositories.moderation import ModerationRepository
from yuko.repositories.ops import OpsRepository
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.repositories.summaries import SummaryRepository
from yuko.repositories.users import UserRepository
from yuko.repositories.watch_tasks import WatchTaskRepository
from yuko.repositories.work_items import WorkItemRepository
from yuko.services.memory import callback_data


class PrivacyService:
    def __init__(
        self,
        users: UserRepository,
        *,
        facts: FactRepository | None = None,
        messages: MessageRepository | None = None,
        summaries: SummaryRepository | None = None,
        watches: WatchTaskRepository | None = None,
        work_items: WorkItemRepository | None = None,
        pending: PendingActionRepository | None = None,
        ops: OpsRepository | None = None,
        moderation: ModerationRepository | None = None,
        chats: ChatRepository | None = None,
        deletable: DeletableMessageRepository | None = None,
        gaps: GapRepository | None = None,
    ) -> None:
        self._users = users
        self._facts = facts
        self._messages = messages
        self._summaries = summaries
        self._watches = watches
        self._work_items = work_items
        self._pending = pending
        self._ops = ops
        self._moderation = moderation
        self._chats = chats
        self._deletable = deletable
        self._gaps = gaps

    async def is_opted_out(self, user_id: int) -> bool:
        user = await self._users.get(user_id)
        return bool(user and user.opted_out)

    async def set_opt_out(self, user_id: int, opted_out: bool) -> User | None:
        existing = await self._users.get(user_id)
        if existing is None:
            await self._users.upsert(user_id=user_id)
        return await self._users.set_opt_out(user_id, opted_out)

    async def record_copy(self, *, chat_id: int, message_id: int, user_id: int, kind: str) -> None:
        if self._deletable is None:
            return
        await self._deletable.record(chat_id=chat_id, message_id=message_id, user_id=user_id, kind=kind)

    async def settings_screen(self, user_id: int, language: str, chat_id: int) -> Screen:
        strings = catalog(language)
        user = await self._users.get(user_id)
        opted = bool(user and user.opted_out)
        preferred = user.preferred_language if user and user.preferred_language else strings.SETTINGS_LANGUAGE_AUTO
        status = strings.SETTINGS_READING_OFF if opted else strings.SETTINGS_READING_ON
        text = strings.SETTINGS_BODY.format(reading=status, language=preferred)
        toggle_label = strings.SETTINGS_OPT_IN if opted else strings.SETTINGS_OPT_OUT
        rows: list[tuple[Button, ...]] = []
        if self._pending is not None:
            expires = datetime.now(timezone.utc) + timedelta(days=1)
            toggle = await self._pending.add(
                kind="settings_action",
                chat_id=chat_id,
                owner_user_id=user_id,
                expires_at=expires,
                payload={"action": "toggle_opt", "language": language, "chat_id": chat_id},
            )
            lang_uk = await self._pending.add(
                kind="settings_action",
                chat_id=chat_id,
                owner_user_id=user_id,
                expires_at=expires,
                payload={"action": "language", "language": language, "chat_id": chat_id},
            )
            lang_en = await self._pending.add(
                kind="settings_action",
                chat_id=chat_id,
                owner_user_id=user_id,
                expires_at=expires,
                payload={"action": "language", "language": language, "chat_id": chat_id},
            )
            delete_ask = await self._pending.add(
                kind="settings_action",
                chat_id=chat_id,
                owner_user_id=user_id,
                expires_at=expires,
                payload={"action": "delete_ask", "language": language, "chat_id": chat_id},
            )
            rows.append((Button(toggle_label, callback_data(toggle.id, "opt")),))
            rows.append(
                (
                    Button(strings.SETTINGS_LANG_UK, callback_data(lang_uk.id, "uk")),
                    Button(strings.SETTINGS_LANG_EN, callback_data(lang_en.id, "en")),
                )
            )
            rows.append((Button(strings.SETTINGS_DELETE, callback_data(delete_ask.id, "ask"), style="danger"),))
        return Screen(text=text, rows=tuple(rows))

    async def delete_ask_screen(self, user_id: int, language: str, chat_id: int) -> Screen:
        strings = catalog(language)
        if self._pending is None:
            return Screen(text=strings.SETTINGS_DELETE_ASK)
        expires = datetime.now(timezone.utc) + timedelta(days=1)
        confirm = await self._pending.add(
            kind="settings_action",
            chat_id=chat_id,
            owner_user_id=user_id,
            expires_at=expires,
            payload={"action": "delete_confirm", "language": language, "chat_id": chat_id},
        )
        cancel = await self._pending.add(
            kind="settings_action",
            chat_id=chat_id,
            owner_user_id=user_id,
            expires_at=expires,
            payload={"action": "delete_cancel", "language": language, "chat_id": chat_id},
        )
        return Screen(
            text=strings.SETTINGS_DELETE_ASK,
            rows=(
                (
                    Button(strings.SETTINGS_DELETE_YES, callback_data(confirm.id, "yes"), style="danger"),
                    Button(strings.SETTINGS_DELETE_NO, callback_data(cancel.id, "no")),
                ),
            ),
        )

    def group_settings_notice(self, language: str) -> Screen:
        strings = catalog(language)
        return Screen(
            text=strings.SETTINGS_GROUP_NOTICE,
            deep_link_payload="settings",
            deep_link_label=strings.SETTINGS_OPEN_DM,
        )

    async def delete_my_data(self, user_id: int) -> DeletionResult:
        """Erase one person's stored data using the accepted deletion rules."""
        copies: list[TelegramCopy] = []
        if self._deletable is not None:
            copies.extend(await self._deletable.list_for_user(user_id))
        if self._watches is not None:
            for chat_id, message_id in await self._watches.delivered_for_owner(user_id):
                copies.append(TelegramCopy(chat_id=chat_id, message_id=message_id))
        if self._moderation is not None:
            for chat_id, message_id in await self._moderation.staff_copies_for_user(user_id):
                copies.append(TelegramCopy(chat_id=chat_id, message_id=message_id))

        chat_ids: set[int] = set()
        if self._messages is not None:
            chat_ids.update(await self._messages.chat_ids_for_user(user_id))
        if self._chats is not None:
            chat_ids.update(await self._chats.chat_ids_for_member(user_id))

        if self._facts is not None:
            await self._facts.delete_for_user(user_id)
        if self._messages is not None:
            await self._messages.delete_for_user(user_id)
            await self._messages.delete_bot_messages_for_user(user_id)
        if self._summaries is not None:
            await self._summaries.delete_for_user(user_id)
            await self._summaries.delete_chat_summaries(sorted(chat_ids))
        if self._watches is not None:
            await self._watches.delete_for_owner(user_id)
        if self._work_items is not None:
            await self._work_items.delete_private_for_user(user_id)
            await self._work_items.unassign_user(user_id)
        if self._pending is not None:
            await self._pending.delete_for_owner(user_id)
        if self._ops is not None:
            await self._ops.delete_feedback_for_user(user_id)
        if self._gaps is not None:
            await self._gaps.delete_for_user(user_id)
        if self._moderation is not None:
            await self._moderation.blank_excerpts_for_user(user_id)
            await self._moderation.clear_warn_usernames(user_id)
        if self._deletable is not None:
            await self._deletable.delete_for_user(user_id)

        unique: dict[tuple[int, int], TelegramCopy] = {}
        for item in copies:
            unique[(item.chat_id, item.message_id)] = item
        return DeletionResult(copies=tuple(unique.values()))
