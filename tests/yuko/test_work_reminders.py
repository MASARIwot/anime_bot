"""One due reminder for a shared /todo item."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from yuko.domain.work import WorkItem, due_reminder_at, due_reminder_is_ready
from yuko.i18n import en, uk
from yuko.repositories.chats import PostgresChatRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.repositories.work_items import PostgresWorkItemRepository
from yuko.services.scheduler import Scheduler
from yuko.services.work import WorkContext, WorkService
from yuko.services.work_reminders import WorkReminderService

KYIV = ZoneInfo("Europe/Kyiv")
CREATED = datetime(2026, 12, 20, tzinfo=timezone.utc)


class FakeSender:
    def __init__(self, *, fail_chats: set[int] | None = None) -> None:
        self.sent: list[tuple[int, int, str]] = []
        self.fail_chats = fail_chats or set()

    async def send_html(self, chat_id: int, thread_id: int, text: str) -> int:
        if chat_id in self.fail_chats:
            raise RuntimeError("bot was blocked by the user")
        self.sent.append((chat_id, thread_id, text))
        return 100 + len(self.sent)


class FrozenClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _item(**overrides) -> WorkItem:
    base = dict(
        id=1,
        chat_id=-100,
        thread_id=0,
        created_by=7,
        visibility="chat",
        title="молоко",
        status="open",
        assignee_user_id=8,
        progress_note=None,
        blocker_note=None,
        depends_on_id=None,
        created_at=CREATED,
        updated_at=CREATED,
        closed_at=None,
        due_at=datetime(2026, 12, 26, 0, 0, tzinfo=KYIV).astimezone(timezone.utc),
        due_has_time=False,
    )
    base.update(overrides)
    return WorkItem(**base)


def _work(sessions, clock=None) -> WorkService:
    return WorkService(
        PostgresWorkItemRepository(sessions),
        PostgresUserRepository(sessions),
        PostgresChatRepository(sessions),
        clock=clock,
    )


def _reminders(sessions, sender, clock) -> WorkReminderService:
    return WorkReminderService(
        PostgresWorkItemRepository(sessions),
        PostgresUserRepository(sessions),
        PostgresChatRepository(sessions),
        sender=sender,
        clock=clock,
    )


def _ctx(**overrides) -> WorkContext:
    base = dict(
        user_id=7,
        chat_id=-100,
        thread_id=0,
        chat_type="supergroup",
        language="uk",
    )
    base.update(overrides)
    return WorkContext(**base)


async def _seed(sessions) -> None:
    users = PostgresUserRepository(sessions)
    chats = PostgresChatRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", username="olha")
    await users.upsert(user_id=8, first_name="Іра", username="ira")
    await chats.upsert(chat_id=-100, chat_type="supergroup", title="Кафе")
    await chats.touch_member(-100, 7)
    await chats.touch_member(-100, 8)


def test_help_and_usage_mention_the_one_due_reminder() -> None:
    assert "один раз нагадую" in uk.HELP_PRIVATE
    assert "один раз нагадую" in uk.HELP_GROUP
    assert "один раз нагадую" in uk.TODO_USAGE
    assert "remind this chat once" in en.HELP_PRIVATE
    assert "remind this chat once" in en.HELP_GROUP
    assert "remind this chat once" in en.TODO_USAGE
    assert "чи вже було нагадування" in uk.PRIVACY
    assert "whether the due reminder was already sent" in en.PRIVACY


def test_date_only_reminder_waits_until_nine_kyiv() -> None:
    item = _item()
    moment = due_reminder_at(item)
    assert moment is not None
    local = moment.astimezone(KYIV)
    assert local.hour == 9 and local.minute == 0
    assert local.date().isoformat() == "2026-12-26"
    before = datetime(2026, 12, 26, 8, 59, tzinfo=KYIV)
    at_nine = datetime(2026, 12, 26, 9, 0, tzinfo=KYIV)
    assert not due_reminder_is_ready(item, before)
    assert due_reminder_is_ready(item, at_nine)
    timed = _item(
        due_at=datetime(2026, 12, 26, 18, 0, tzinfo=KYIV).astimezone(timezone.utc),
        due_has_time=True,
    )
    assert not due_reminder_is_ready(timed, datetime(2026, 12, 26, 17, 59, tzinfo=KYIV))
    assert due_reminder_is_ready(timed, datetime(2026, 12, 26, 18, 0, tzinfo=KYIV))
    closed = _item(status="done")
    assert not due_reminder_is_ready(closed, at_nine)
    blocked = _item(status="blocked")
    assert due_reminder_is_ready(blocked, at_nine)


@pytest.mark.asyncio
async def test_date_only_item_reminds_once_after_nine(sessions) -> None:
    await _seed(sessions)
    clock = FrozenClock(datetime(2026, 12, 26, 8, 30, tzinfo=KYIV))
    work = _work(sessions, clock=clock)
    await work.handle_command("add Молоко", _ctx())
    item_id = (await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0))[0].id
    await work.handle_command(f"{item_id} due сьогодні", _ctx())
    sender = FakeSender()
    reminders = _reminders(sessions, sender, clock)
    assert await reminders.run_due() == []
    clock.now = datetime(2026, 12, 26, 9, 0, tzinfo=KYIV)
    sent = await reminders.run_due()
    assert sent == [item_id]
    assert len(sender.sent) == 1
    chat_id, thread_id, text = sender.sent[0]
    assert chat_id == -100
    assert thread_id == 0
    assert f"#{item_id}" in text
    assert "Молоко" in text
    assert 'tg://user?id=7' in text
    assert "Оля" in text
    stored = await PostgresWorkItemRepository(sessions).get(item_id)
    assert stored is not None and stored.due_reminded_at is not None
    restarted = _reminders(sessions, sender, clock)
    assert await restarted.run_due() == []
    assert len(sender.sent) == 1


@pytest.mark.asyncio
async def test_timed_item_reminds_in_its_topic_and_mentions_assignee(sessions) -> None:
    await _seed(sessions)
    clock = FrozenClock(datetime(2026, 12, 26, 17, 0, tzinfo=KYIV))
    work = _work(sessions, clock=clock)
    repo = PostgresWorkItemRepository(sessions)
    item = await repo.create(
        chat_id=-100,
        thread_id=12,
        created_by=7,
        visibility="chat",
        title="Меню",
        assignee_user_id=8,
        due_at=datetime(2026, 12, 26, 18, 0, tzinfo=KYIV).astimezone(timezone.utc),
        due_has_time=True,
    )
    sender = FakeSender()
    reminders = _reminders(sessions, sender, clock)
    assert await reminders.run_due() == []
    clock.now = datetime(2026, 12, 26, 18, 0, tzinfo=KYIV)
    assert await reminders.run_due() == [item.id]
    assert sender.sent[0][0] == -100
    assert sender.sent[0][1] == 12
    assert 'tg://user?id=8' in sender.sent[0][2]
    assert "Іра" in sender.sent[0][2]
    assert await reminders.run_due() == []


@pytest.mark.asyncio
async def test_changed_or_cleared_due_and_closed_items(sessions) -> None:
    await _seed(sessions)
    clock = FrozenClock(datetime(2026, 12, 26, 12, 0, tzinfo=KYIV))
    work = _work(sessions, clock=clock)
    repo = PostgresWorkItemRepository(sessions)
    await work.handle_command("add Молоко", _ctx())
    item_id = (await repo.list_in_thread(-100, 0))[0].id
    await work.handle_command(f"{item_id} due 26.12 11:00", _ctx())
    sender = FakeSender()
    reminders = _reminders(sessions, sender, clock)
    assert await reminders.run_due() == [item_id]
    await work.handle_command(f"{item_id} due 26.12 11:30", _ctx())
    cleared_mark = await repo.get(item_id)
    assert cleared_mark is not None and cleared_mark.due_reminded_at is None
    assert await reminders.run_due() == [item_id]
    assert len(sender.sent) == 2
    await work.handle_command(f"{item_id} due none", _ctx())
    clock.now = datetime(2026, 12, 26, 19, 0, tzinfo=KYIV)
    assert await reminders.run_due() == []
    await work.handle_command("add Меню", _ctx())
    second = (await repo.list_in_thread(-100, 0))[-1].id
    await work.handle_command(f"{second} due 26.12 11:00", _ctx())
    await work.handle_command(f"{second} done", _ctx())
    assert await reminders.run_due() == []
    await work.handle_command("add Столи", _ctx())
    third = (await repo.list_in_thread(-100, 0))[-1].id
    await work.handle_command(f"{third} due 26.12 11:00", _ctx())
    await work.handle_command(f"{third} cancel", _ctx())
    assert await reminders.run_due() == []
    assert len(sender.sent) == 2


@pytest.mark.asyncio
async def test_blocked_and_unassigned_items_still_remind(sessions) -> None:
    await _seed(sessions)
    clock = FrozenClock(datetime(2026, 12, 26, 12, 0, tzinfo=KYIV))
    work = _work(sessions, clock=clock)
    repo = PostgresWorkItemRepository(sessions)
    blocked = await repo.create(
        chat_id=-100,
        thread_id=0,
        created_by=7,
        visibility="chat",
        title="Постачання",
        status="blocked",
        assignee_user_id=8,
        blocker_note="чекаємо постачальника",
        due_at=datetime(2026, 12, 25, 10, 0, tzinfo=KYIV).astimezone(timezone.utc),
        due_has_time=True,
    )
    loose = await repo.create(
        chat_id=-100,
        thread_id=0,
        created_by=7,
        visibility="chat",
        title="Серветки",
        assignee_user_id=None,
        due_at=datetime(2026, 12, 25, 10, 0, tzinfo=KYIV).astimezone(timezone.utc),
        due_has_time=True,
    )
    sender = FakeSender()
    reminders = _reminders(sessions, sender, clock)
    sent = await reminders.run_due()
    assert set(sent) == {blocked.id, loose.id}
    texts = "\n".join(row[2] for row in sender.sent)
    assert "Постачання" in texts
    assert "Серветки" in texts
    assert "Виконавця немає" in texts
    assert await reminders.run_due() == []


@pytest.mark.asyncio
async def test_failed_send_retries_and_private_chat_can_use_english(sessions) -> None:
    users = PostgresUserRepository(sessions)
    chats = PostgresChatRepository(sessions)
    await users.upsert(user_id=7, first_name="Olha", username="olha")
    await users.set_preferred_language(7, "en")
    await chats.upsert(chat_id=7, chat_type="private", title="Olha")
    clock = FrozenClock(datetime(2026, 12, 26, 12, 0, tzinfo=KYIV))
    repo = PostgresWorkItemRepository(sessions)
    item = await repo.create(
        chat_id=7,
        thread_id=0,
        created_by=7,
        visibility="private",
        title="Milk",
        assignee_user_id=7,
        due_at=datetime(2026, 12, 26, 11, 0, tzinfo=KYIV).astimezone(timezone.utc),
        due_has_time=True,
    )
    failing = FakeSender(fail_chats={7})
    reminders = _reminders(sessions, failing, clock)
    assert await reminders.run_due() == []
    stored = await repo.get(item.id)
    assert stored is not None and stored.due_reminded_at is None
    sender = FakeSender()
    reminders = _reminders(sessions, sender, clock)
    assert await reminders.run_due() == [item.id]
    assert sender.sent[0][0] == 7
    assert sender.sent[0][2].startswith("Reminder:")
    assert "Milk" in sender.sent[0][2]


@pytest.mark.asyncio
async def test_scheduler_runs_work_reminders(sessions) -> None:
    await _seed(sessions)
    clock = FrozenClock(datetime(2026, 12, 26, 12, 0, tzinfo=KYIV))
    repo = PostgresWorkItemRepository(sessions)
    item = await repo.create(
        chat_id=-100,
        thread_id=0,
        created_by=7,
        visibility="chat",
        title="Молоко",
        assignee_user_id=7,
        due_at=datetime(2026, 12, 26, 11, 0, tzinfo=KYIV).astimezone(timezone.utc),
        due_has_time=True,
    )
    sender = FakeSender()
    reminders = _reminders(sessions, sender, clock)

    class QuietWatches:
        async def run_due(self) -> list[int]:
            return []

    ran = await Scheduler(QuietWatches(), work_reminders=reminders).run_once()  # type: ignore[arg-type]
    assert ran == []
    assert sender.sent
    stored = await repo.get(item.id)
    assert stored is not None and stored.due_reminded_at is not None


@pytest.mark.asyncio
async def test_stale_edit_does_not_clear_a_sent_reminder(sessions) -> None:
    await _seed(sessions)
    clock = FrozenClock(datetime(2026, 12, 26, 12, 0, tzinfo=KYIV))
    work = _work(sessions, clock=clock)
    repo = PostgresWorkItemRepository(sessions)
    await work.handle_command("add Молоко", _ctx())
    item_id = (await repo.list_in_thread(-100, 0))[0].id
    await work.handle_command(f"{item_id} due 26.12 11:00", _ctx())
    stale = await repo.get(item_id)
    assert stale is not None
    sender = FakeSender()
    reminders = _reminders(sessions, sender, clock)
    assert await reminders.run_due() == [item_id]
    await repo.save(replace(stale, progress_note="вже купила", status="doing"))
    stored = await repo.get(item_id)
    assert stored is not None
    assert stored.progress_note == "вже купила"
    assert stored.due_reminded_at is not None
    assert await reminders.run_due() == []
    assert len(sender.sent) == 1


@pytest.mark.asyncio
async def test_failed_reload_after_claim_releases_the_mark(sessions) -> None:
    await _seed(sessions)
    clock = FrozenClock(datetime(2026, 12, 26, 12, 0, tzinfo=KYIV))
    repo = PostgresWorkItemRepository(sessions)
    item = await repo.create(
        chat_id=-100,
        thread_id=0,
        created_by=7,
        visibility="chat",
        title="Молоко",
        assignee_user_id=7,
        due_at=datetime(2026, 12, 26, 11, 0, tzinfo=KYIV).astimezone(timezone.utc),
        due_has_time=True,
    )

    class BrokenReload:
        def __init__(self, inner: PostgresWorkItemRepository) -> None:
            self._inner = inner

        def __getattr__(self, name: str):
            return getattr(self._inner, name)

        async def get(self, item_id: int):
            raise RuntimeError("reload failed")

    sender = FakeSender()
    reminders = WorkReminderService(
        BrokenReload(repo),  # type: ignore[arg-type]
        PostgresUserRepository(sessions),
        PostgresChatRepository(sessions),
        sender=sender,
        clock=clock,
    )
    assert await reminders.run_due() == []
    stored = await repo.get(item.id)
    assert stored is not None and stored.due_reminded_at is None
    assert sender.sent == []
    healthy = _reminders(sessions, sender, clock)
    assert await healthy.run_due() == [item.id]


@pytest.mark.asyncio
async def test_cancel_before_send_releases_the_mark(sessions) -> None:
    await _seed(sessions)
    clock = FrozenClock(datetime(2026, 12, 26, 12, 0, tzinfo=KYIV))
    repo = PostgresWorkItemRepository(sessions)
    item = await repo.create(
        chat_id=-100,
        thread_id=0,
        created_by=7,
        visibility="chat",
        title="Молоко",
        assignee_user_id=7,
        due_at=datetime(2026, 12, 26, 11, 0, tzinfo=KYIV).astimezone(timezone.utc),
        due_has_time=True,
    )

    class CancelReload:
        def __init__(self, inner: PostgresWorkItemRepository) -> None:
            self._inner = inner

        def __getattr__(self, name: str):
            return getattr(self._inner, name)

        async def get(self, item_id: int):
            raise asyncio.CancelledError

    sender = FakeSender()
    reminders = WorkReminderService(
        CancelReload(repo),  # type: ignore[arg-type]
        PostgresUserRepository(sessions),
        PostgresChatRepository(sessions),
        sender=sender,
        clock=clock,
    )
    with pytest.raises(asyncio.CancelledError):
        await reminders.run_due()
    stored = await repo.get(item.id)
    assert stored is not None and stored.due_reminded_at is None
    assert sender.sent == []
