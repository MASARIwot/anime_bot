"""Watch setup, scheduler delivery, and /tasks actions."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from tests.yuko.fakes import FakeWeb
from tests.yuko.helpers import turn
from yuko.agents.research import ResearchReport
from yuko.domain.watch import WatchTask
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.repositories.watch_tasks import PostgresWatchTaskRepository
from yuko.services.callbacks import CallbackService, parse_callback
from yuko.services.memory import MemoryService
from yuko.services.privacy import PrivacyService
from yuko.services.scheduler import Scheduler
from yuko.services.watch import (
    WatchService,
    format_report,
    is_fuzzy,
    next_run_at,
    parse_cadence,
    wants_public_group,
)
from yuko.repositories.facts import PostgresFactRepository


class FakeAnimeMany:
    def __init__(self, shows: list[dict] | None = None) -> None:
        self.shows = shows or []

    async def search(self, query: str) -> dict | None:
        found = await self.search_many(query)
        return found[0] if found else None

    async def search_many(self, query: str, limit: int = 5) -> list[dict]:
        return list(self.shows)[:limit]

    async def currently_airing(self, limit: int = 8) -> list[dict]:
        return []


class FakeResearch:
    def __init__(self, report: ResearchReport | None = None) -> None:
        self.report = report or ResearchReport(
            title="Frieren <news>",
            findings="A new episode & trailer appeared.",
            sources=("https://example.test/a?x=1&y=2",),
            language="uk",
            changed=True,
        )
        self.calls = 0
        self.last_public = False

    async def research(self, **kwargs) -> ResearchReport:
        self.calls += 1
        self.last_public = bool(kwargs.get("public"))
        return self.report


class FakeSender:
    def __init__(self, *, fail_chats: set[int] | None = None) -> None:
        self.sent: list[tuple[int, int, str]] = []
        self.fail_chats = fail_chats or set()
        self._next_id = 100

    async def send_html(self, chat_id: int, thread_id: int, text: str) -> int:
        if chat_id in self.fail_chats:
            raise RuntimeError("bot was blocked by the user")
        self.sent.append((chat_id, thread_id, text))
        self._next_id += 1
        return self._next_id


def _service(sessions, *, anime=None, research=None, sender=None, clock=None) -> tuple[WatchService, PostgresWatchTaskRepository, FakeResearch, FakeSender]:
    watches = PostgresWatchTaskRepository(sessions)
    pending = PostgresPendingActionRepository(sessions)
    reporter = research or FakeResearch()
    delivery = sender or FakeSender()
    service = WatchService(
        watches,
        pending,
        reporter,
        anime=anime or FakeAnimeMany([{"title": "Frieren: Beyond Journey's End"}]),
        web=FakeWeb(),
        users=PostgresUserRepository(sessions),
        sender=delivery,
        clock=clock,
    )
    return service, watches, reporter, delivery


def _tokens(screen) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for row in screen.rows:
        for button in row:
            parsed = parse_callback(button.callback_data)
            if parsed:
                found.append(parsed)
                assert button.callback_data is not None
                assert len(button.callback_data.encode("utf-8")) <= 64
                assert button.callback_data.startswith("cb:")
    return found


async def _tap(
    callbacks: CallbackService,
    screen,
    verb: str,
    actor: int,
    chat_id: int,
    language_code: str | None = None,
):
    for token, found_verb in _tokens(screen):
        if found_verb == verb:
            return await callbacks.handle(
                f"cb:{token}:{verb}",
                actor,
                chat_id=chat_id,
                language_code=language_code,
            )
    raise AssertionError(f"no button for {verb}")


def test_fuzzy_names_and_cadence_parsing() -> None:
    assert is_fuzzy("аніме")
    assert is_fuzzy("news", ambiguous=False)
    assert is_fuzzy("Frieren", ambiguous=True)
    assert not is_fuzzy("Frieren")
    assert parse_cadence("щотижня") == "weekly"
    assert parse_cadence("every month") == "monthly"
    assert parse_cadence("tomorrow") is None
    assert wants_public_group("стеж для групи за новинами аніме", "supergroup")
    assert not wants_public_group("стеж за Frieren", "supergroup")
    assert not wants_public_group("watch for the group", "private")


def test_next_run_uses_kyiv_morning() -> None:
    after = datetime(2026, 12, 11, 6, 0, tzinfo=timezone.utc)
    first = next_run_at("weekly", "Europe/Kyiv", 10, after=after, first=True)
    local = first.astimezone(ZoneInfo("Europe/Kyiv"))
    assert local.hour == 10
    assert local.minute == 0
    later = next_run_at("weekly", "Europe/Kyiv", 10, after=first, first=False)
    assert later - first == timedelta(days=7)
    monthly = next_run_at("monthly", "Europe/Kyiv", 10, after=first, first=False)
    assert monthly.astimezone(ZoneInfo("Europe/Kyiv")).hour == 10
    assert monthly > first


def test_report_escapes_html() -> None:
    body = format_report(
        ResearchReport(
            title="<b>Title</b>",
            findings="A & B <script>",
            sources=("https://example.test/?a=1&b=2",),
        )
    )
    assert "<script>" not in body
    assert "&lt;b&gt;Title&lt;/b&gt;" in body
    assert "A &amp; B &lt;script&gt;" in body
    assert "&amp;" in body
    assert '<a href="https://example.test/?a=1&amp;b=2">' in body
    assert "https://example.test/?a=1&amp;b=2</a>" in body


@pytest.mark.asyncio
async def test_ambiguous_name_asks_before_locking(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnimeMany(
        [
            {"title": "Fate/stay night"},
            {"title": "Fate/Zero"},
            {"title": "Fate/Apocrypha"},
        ]
    )
    service, watches, _research, _sender = _service(sessions, anime=anime)
    result = await service.start(
        turn(chat_type="private", chat_id=7, text="стеж за аніме Fate", user_id=7),
        query="Fate",
        ambiguous=True,
        language="uk",
    )
    assert result.watch_prompt is not None
    assert result.watch_prompt.force_reply is not None
    assert result.watch_prompt.force_reply.force_reply is True
    labels = [button.text for row in result.watch_prompt.screen.rows for button in row]
    assert "Fate/stay night" in labels
    assert "Fate/Zero" in labels
    tasks = await watches.list_for_owner(7)
    assert tasks[0].status == "awaiting_clarification"
    assert tasks[0].next_run_at is None
    assert tasks[0].timezone == "Europe/Kyiv"
    assert tasks[0].local_hour == 10


@pytest.mark.asyncio
async def test_setup_confirms_before_activation(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    service, watches, _research, _sender = _service(sessions)
    privacy = PrivacyService(users)
    callbacks = CallbackService(
        PostgresPendingActionRepository(sessions),
        MemoryService(PostgresFactRepository(sessions), PostgresPendingActionRepository(sessions)),
        privacy,
        users,
        watch=service,
    )
    result = await service.start(
        turn(chat_type="private", chat_id=7, user_id=7, text="стеж за Frieren щотижня"),
        query="Frieren",
        ambiguous=False,
        language="uk",
    )
    task = (await watches.list_for_owner(7))[0]
    assert task.status == "awaiting_schedule"
    assert task.next_run_at is None
    weekly = await _tap(callbacks, result.watch_prompt.screen, "week", 7, 7)
    assert weekly.edit is not None
    assert "Frieren" in weekly.edit.text
    task = await watches.get(task.id)
    assert task is not None and task.status == "awaiting_confirm"
    assert task.next_run_at is None
    confirmed = await _tap(callbacks, weekly.edit, "yes", 7, 7)
    assert confirmed.changed is True
    task = await watches.get(task.id)
    assert task is not None
    assert task.status == "active"
    assert task.cadence == "weekly"
    assert task.next_run_at is not None
    assert task.chat_id == 7
    assert task.visibility == "private"


@pytest.mark.asyncio
async def test_candidate_then_schedule_confirmation(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnimeMany([{"title": "Fate/stay night"}, {"title": "Fate/Zero"}])
    service, watches, _research, _sender = _service(sessions, anime=anime)
    callbacks = CallbackService(
        PostgresPendingActionRepository(sessions),
        MemoryService(PostgresFactRepository(sessions), PostgresPendingActionRepository(sessions)),
        PrivacyService(users),
        users,
        watch=service,
    )
    started = await service.start(
        turn(chat_type="private", chat_id=7, user_id=7, text="watch Fate anime"),
        query="Fate",
        ambiguous=True,
        language="en",
    )
    picked = await _tap(callbacks, started.watch_prompt.screen, "pick", 7, 7)
    task = (await watches.list_for_owner(7))[0]
    assert task.status == "awaiting_schedule"
    assert task.subject in {"Fate/stay night", "Fate/Zero"}
    assert picked.edit is not None
    monthly = await _tap(callbacks, picked.edit, "month", 7, 7)
    task = await watches.get(task.id)
    assert task is not None and task.status == "awaiting_confirm" and task.cadence == "monthly"
    await _tap(callbacks, monthly.edit, "yes", 7, 7)
    task = await watches.get(task.id)
    assert task is not None and task.status == "active"


@pytest.mark.asyncio
async def test_typed_cadence_and_setup_cancel(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    service, watches, _research, _sender = _service(sessions)
    await service.start(
        turn(chat_type="private", chat_id=7, user_id=7, text="стеж за Frieren"),
        query="Frieren",
        ambiguous=False,
        language="uk",
    )
    task = (await watches.list_for_owner(7))[0]
    pending = PostgresPendingActionRepository(sessions)
    reply = await pending.add(
        kind="watch_schedule",
        chat_id=7,
        owner_user_id=7,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        payload={"task_id": task.id, "language": "uk", "reply": True},
        prompt_message_id=44,
    )
    answered = await service.handle_reply(
        turn(chat_type="private", chat_id=7, user_id=7, text="щомісяця", reply_to_message_id=44),
        reply,
        "uk",
    )
    assert answered.watch_prompt is not None
    task = await watches.get(task.id)
    assert task is not None and task.cadence == "monthly" and task.status == "awaiting_confirm"

    callbacks = CallbackService(
        pending,
        MemoryService(PostgresFactRepository(sessions), pending),
        PrivacyService(users),
        users,
        watch=service,
    )
    cancelled = await _tap(callbacks, answered.watch_prompt.screen, "no", 7, 7)
    assert cancelled.changed is True
    task = await watches.get(task.id)
    assert task is not None and task.status == "cancelled"
    assert task.next_run_at is None


@pytest.mark.asyncio
async def test_personal_group_watch_delivers_to_owner_dm(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    service, watches, research, sender = _service(sessions)
    started = await service.start(
        turn(chat_type="supergroup", chat_id=-100, user_id=7, thread_id=3, text="стеж за Frieren"),
        query="Frieren",
        ambiguous=False,
        language="uk",
    )
    assert started.watch_prompt is not None
    assert started.watch_prompt.private_in_group is True
    task = (await watches.list_for_owner(7))[0]
    assert task.visibility == "private"
    assert task.origin == "group"
    assert task.chat_id == 7
    assert task.origin_chat_id == -100
    callbacks = CallbackService(
        PostgresPendingActionRepository(sessions),
        MemoryService(PostgresFactRepository(sessions), PostgresPendingActionRepository(sessions)),
        PrivacyService(users),
        users,
        watch=service,
    )
    weekly = await _tap(callbacks, started.watch_prompt.screen, "week", 7, -100)
    saved = await _tap(callbacks, weekly.edit, "yes", 7, -100)
    assert saved.notice_chat_id == -100
    assert saved.notice_text
    assert "Frieren" not in (saved.notice_text or "")
    task = await watches.get(task.id)
    assert task is not None
    due = datetime.now(timezone.utc) - timedelta(minutes=1)
    from dataclasses import replace

    await watches.save(replace(task, next_run_at=due, status="active"))
    ran = await Scheduler(service).run_once()
    assert task.id in ran
    assert sender.sent
    assert sender.sent[0][0] == 7
    assert all(item[0] != -100 for item in sender.sent)
    assert "&lt;" in sender.sent[0][2] or "&amp;" in sender.sent[0][2]
    assert "<news>" not in sender.sent[0][2]
    runs = await watches.list_runs(task.id)
    assert runs[-1].status == "ok"
    assert runs[-1].delivered_message_id is not None
    assert research.calls == 1


@pytest.mark.asyncio
async def test_public_group_watch_posts_in_the_group(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    research = FakeResearch(
        ResearchReport(
            title="Group news",
            findings="Short public update. " + ("detail " * 80),
            sources=("https://example.test/group",),
            changed=True,
        )
    )
    service, watches, _research, sender = _service(sessions, research=research)
    started = await service.start(
        turn(
            chat_type="supergroup",
            chat_id=-100,
            user_id=7,
            thread_id=4,
            text="стеж для групи за новинами Frieren",
        ),
        query="Frieren",
        ambiguous=False,
        language="uk",
    )
    assert started.watch_prompt is not None
    assert started.watch_prompt.private_in_group is False
    task = (await watches.list_for_owner(7))[0]
    assert task.visibility == "group"
    assert task.chat_id == -100
    assert task.thread_id == 4
    callbacks = CallbackService(
        PostgresPendingActionRepository(sessions),
        MemoryService(PostgresFactRepository(sessions), PostgresPendingActionRepository(sessions)),
        PrivacyService(users),
        users,
        watch=service,
    )
    weekly = await _tap(callbacks, started.watch_prompt.screen, "week", 7, -100)
    await _tap(callbacks, weekly.edit, "yes", 7, -100)
    task = await watches.get(task.id)
    assert task is not None and task.status == "active"
    from dataclasses import replace

    await watches.save(replace(task, next_run_at=datetime.now(timezone.utc) - timedelta(minutes=1)))
    await service.run_due()
    assert sender.sent[0][0] == -100
    assert sender.sent[0][1] == 4
    assert research.last_public is True
    assert any(item[0] == 7 for item in sender.sent[1:])


@pytest.mark.asyncio
async def test_unchanged_report_sends_nothing(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    service, watches, research, sender = _service(sessions)
    task = await watches.create(
        owner_user_id=7,
        chat_id=7,
        origin_chat_id=7,
        origin="private",
        visibility="private",
        raw_request="watch Frieren",
        status="active",
        cadence="weekly",
        subject="Frieren",
        subject_kind="anime",
        query="Frieren",
        next_run_at=datetime.now(timezone.utc) - timedelta(minutes=1),
    )
    await service.run_due()
    assert len(sender.sent) == 1
    stored = await watches.get(task.id)
    assert stored is not None and stored.last_result_hash
    from dataclasses import replace

    await watches.save(
        replace(
            stored,
            next_run_at=datetime.now(timezone.utc) - timedelta(minutes=1),
            locked_until=None,
            status="active",
        )
    )
    sender.sent.clear()
    await service.run_due()
    assert sender.sent == []
    runs = await watches.list_runs(task.id)
    assert runs[-1].status == "unchanged"
    assert research.calls == 2


@pytest.mark.asyncio
async def test_tasks_keyboard_one_labeled_row_per_task(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    service, watches, _research, _sender = _service(sessions)
    await watches.create(
        owner_user_id=7,
        chat_id=7,
        origin_chat_id=7,
        origin="private",
        visibility="private",
        raw_request="watch Totoro news",
        status="awaiting_schedule",
        subject="Totoro news",
        subject_kind="anime",
        query="Totoro news",
    )
    await watches.create(
        owner_user_id=7,
        chat_id=7,
        origin_chat_id=7,
        origin="private",
        visibility="private",
        raw_request="watch Mushishi news",
        status="awaiting_schedule",
        subject="new Mushishi news",
        subject_kind="anime",
        query="Mushishi",
    )
    await watches.create(
        owner_user_id=7,
        chat_id=7,
        origin_chat_id=7,
        origin="private",
        visibility="private",
        raw_request="watch Mushishi",
        status="active",
        cadence="weekly",
        subject="news about Mushishi",
        subject_kind="anime",
        query="Mushishi",
        next_run_at=datetime.now(timezone.utc) + timedelta(days=1),
    )
    # UA-first: live traffic is mostly Ukrainian; EN catalog must still render.
    screen = await service.tasks_screen(user_id=7, chat_id=7, thread_id=0, language="uk")
    assert " — " not in screen.text
    assert "· —" not in screen.text
    assert "1. news about Mushishi · активне · Щотижня" in screen.text
    assert "2. new Mushishi news · очікує розклад" in screen.text
    assert "3. Totoro news · очікує розклад" in screen.text
    assert len(screen.rows) == 3
    labels = [[button.text for button in row] for row in screen.rows]
    assert labels[0] == ["Пауза · 1", "Скасувати · 1"]
    assert labels[1] == ["Скасувати · 2"]
    assert labels[2] == ["Скасувати · 3"]
    assert all(button.style == "danger" for row in screen.rows for button in row if "Скасувати" in button.text)
    assert screen.rows[0][0].style is None
    en = await service.tasks_screen(user_id=7, chat_id=7, thread_id=0, language="en")
    assert ["Pause · 1", "Cancel · 1"] == [button.text for button in en.rows[0]]
    assert "1. news about Mushishi · active · Weekly" in en.text


@pytest.mark.asyncio
async def test_stale_force_reply_copies_for_schedule_prompt(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    service, watches, _research, _sender = _service(sessions)
    pending = PostgresPendingActionRepository(sessions)
    task = await watches.create(
        owner_user_id=7,
        chat_id=7,
        origin_chat_id=7,
        origin="private",
        visibility="private",
        raw_request="watch Totoro",
        status="awaiting_schedule",
        subject="Totoro",
        subject_kind="anime",
        query="Totoro",
    )
    reply = await pending.add(
        kind="watch_schedule",
        chat_id=7,
        owner_user_id=7,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        payload={"task_id": task.id, "language": "en", "reply": True},
        prompt_message_id=4242,
    )
    await pending.add(
        kind="watch_schedule",
        chat_id=7,
        owner_user_id=7,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        payload={"task_id": task.id, "language": "en"},
        prompt_message_id=1001,
    )
    copies = await service.stale_force_reply_copies(user_id=7, chat_id=7)
    assert len(copies) == 1
    assert copies[0].message_id == 4242
    assert copies[0].chat_id == 7
    scoped = await service.stale_force_reply_copies(user_id=7, chat_id=7, task_id=task.id)
    assert scoped == copies
    assert reply.prompt_message_id == 4242


@pytest.mark.asyncio
async def test_tasks_pause_resume_and_cancel_confirmation(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Інша")
    service, watches, _research, _sender = _service(sessions)
    task = await watches.create(
        owner_user_id=7,
        chat_id=7,
        origin_chat_id=7,
        origin="private",
        visibility="private",
        raw_request="watch Frieren",
        status="active",
        cadence="weekly",
        subject="Frieren <one>",
        subject_kind="anime",
        query="Frieren",
        next_run_at=datetime.now(timezone.utc) + timedelta(days=1),
    )
    await watches.create(
        owner_user_id=8,
        chat_id=8,
        origin_chat_id=8,
        origin="private",
        visibility="private",
        raw_request="someone else",
        status="active",
        cadence="monthly",
        subject="Other",
    )
    screen = await service.tasks_screen(user_id=7, chat_id=7, thread_id=0, language="uk")
    assert "Frieren &lt;one&gt;" in screen.text
    assert "Other" not in screen.text
    callbacks = CallbackService(
        PostgresPendingActionRepository(sessions),
        MemoryService(PostgresFactRepository(sessions), PostgresPendingActionRepository(sessions)),
        PrivacyService(users),
        users,
        watch=service,
    )
    paused = await _tap(callbacks, screen, "pause", 7, 7)
    stored = await watches.get(task.id)
    assert stored is not None and stored.status == "paused"
    assert paused.edit is not None
    resumed = await _tap(callbacks, paused.edit, "resume", 7, 7)
    stored = await watches.get(task.id)
    assert stored is not None and stored.status == "active"
    assert resumed.edit is not None
    asked = await _tap(callbacks, resumed.edit, "ask", 7, 7)
    stored = await watches.get(task.id)
    assert stored is not None and stored.status == "active"
    assert asked.edit is not None
    dropped = await _tap(callbacks, asked.edit, "drop", 7, 7)
    stored = await watches.get(task.id)
    assert stored is not None and stored.status == "cancelled"
    assert dropped.changed is True
    foreign = await callbacks.handle(
        next(
            button.callback_data
            for row in screen.rows
            for button in row
            if button.callback_data and button.callback_data.endswith(":pause")
        ),
        8,
        chat_id=7,
    )
    assert foreign.alert is True


@pytest.mark.asyncio
async def test_undeliverable_private_report_stays_out_of_the_group(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    sender = FakeSender(fail_chats={7})
    service, watches, _research, _sender = _service(sessions, sender=sender)
    task = await watches.create(
        owner_user_id=7,
        chat_id=7,
        origin_chat_id=-100,
        origin="group",
        visibility="private",
        raw_request="стеж за Frieren",
        status="active",
        cadence="weekly",
        subject="Frieren",
        subject_kind="anime",
        query="Frieren",
        next_run_at=datetime.now(timezone.utc) - timedelta(minutes=1),
    )
    await service.run_due()
    runs = await watches.list_runs(task.id)
    assert runs[-1].status == "undeliverable"
    assert all(item[0] != -100 or "Frieren" not in item[2] for item in sender.sent)
    assert any(item[0] == -100 for item in sender.sent)
    stored = await watches.get(task.id)
    assert stored is not None and stored.failure_count == 1
    assert stored.last_error


@pytest.mark.asyncio
async def test_three_failures_pause_the_task(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    sender = FakeSender(fail_chats={7, -100})
    service, watches, _research, _sender = _service(sessions, sender=sender)
    task = await watches.create(
        owner_user_id=7,
        chat_id=7,
        origin_chat_id=-100,
        origin="group",
        visibility="private",
        raw_request="стеж за Frieren",
        status="active",
        cadence="weekly",
        subject="Frieren",
        subject_kind="anime",
        query="Frieren",
        next_run_at=datetime.now(timezone.utc) - timedelta(minutes=1),
    )
    from dataclasses import replace

    for _ in range(3):
        current = await watches.get(task.id)
        assert current is not None
        await watches.save(
            replace(
                current,
                next_run_at=datetime.now(timezone.utc) - timedelta(minutes=1),
                locked_until=None,
                status="active" if current.status != "paused" else current.status,
            )
        )
        if (await watches.get(task.id)).status == "paused":
            break
        await service.run_due()
    stored = await watches.get(task.id)
    assert stored is not None
    assert stored.status == "paused"
    assert stored.failure_count >= 3


@pytest.mark.asyncio
async def test_claim_due_skips_a_locked_task(sessions) -> None:
    watches = PostgresWatchTaskRepository(sessions)
    due = datetime.now(timezone.utc) - timedelta(minutes=1)
    task = await watches.create(
        owner_user_id=7,
        chat_id=7,
        origin_chat_id=7,
        origin="private",
        visibility="private",
        raw_request="watch",
        status="active",
        cadence="weekly",
        next_run_at=due,
    )
    first = await watches.claim_due()
    assert [item.id for item in first] == [task.id]
    assert await watches.claim_due() == []
    await watches.extend_lease(task.id)
    assert await watches.claim_due() == []


@pytest.mark.asyncio
async def test_other_member_cannot_confirm_a_watch(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    service, _watches, _research, _sender = _service(sessions)
    started = await service.start(
        turn(chat_type="private", chat_id=7, user_id=7, text="стеж за Frieren"),
        query="Frieren",
        ambiguous=False,
        language="uk",
    )
    callbacks = CallbackService(
        PostgresPendingActionRepository(sessions),
        MemoryService(PostgresFactRepository(sessions), PostgresPendingActionRepository(sessions)),
        PrivacyService(users),
        users,
        watch=service,
    )
    token, verb = _tokens(started.watch_prompt.screen)[0]
    outcome = await callbacks.handle(f"cb:{token}:{verb}", 8, chat_id=7)
    assert outcome.alert is True
    assert outcome.changed is False


def test_watch_task_type_is_available() -> None:
    assert WatchTask.__name__ == "WatchTask"


def _callbacks(sessions, users, service) -> CallbackService:
    pending = PostgresPendingActionRepository(sessions)
    return CallbackService(
        pending,
        MemoryService(PostgresFactRepository(sessions), pending),
        PrivacyService(users),
        users,
        watch=service,
    )


@pytest.mark.asyncio
async def test_watch_callbacks_stay_ukrainian_when_telegram_language_is_en(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    anime = FakeAnimeMany(
        [
            {"title": "Sousou no Frieren"},
            {"title": "Frieren: Beyond Journey's End"},
        ]
    )
    service, watches, _research, _sender = _service(sessions, anime=anime)
    callbacks = _callbacks(sessions, users, service)
    started = await service.start(
        turn(
            chat_type="supergroup",
            chat_id=-5530821534,
            user_id=7,
            text="Юко, стеж за Frieren щотижня",
            language_code="en",
        ),
        query="Frieren",
        ambiguous=True,
        language="uk",
    )
    assert started.watch_prompt is not None
    assert "Назва неоднозначна" in started.watch_prompt.screen.text
    picked = await _tap(
        callbacks, started.watch_prompt.screen, "pick", 7, -5530821534, language_code="en"
    )
    assert picked.edit is not None
    assert "Як часто перевіряти?" in picked.edit.text
    assert "How often should I check?" not in picked.edit.text
    weekly = await _tap(callbacks, picked.edit, "week", 7, -5530821534, language_code="en")
    assert weekly.edit is not None
    assert "Підтверди стеження." in weekly.edit.text
    assert "Confirm this watch." not in weekly.edit.text
    saved = await _tap(callbacks, weekly.edit, "yes", 7, -5530821534, language_code="en")
    assert saved.edit is not None
    assert "Стеження збережено." in saved.edit.text
    assert "Watch saved." not in saved.edit.text
    assert saved.toast == "Збережено"
    task = (await watches.list_for_owner(7))[0]
    assert task.status == "active"
    screen = await service.tasks_screen(
        user_id=7, chat_id=-5530821534, thread_id=0, language="uk"
    )
    paused = await _tap(callbacks, screen, "pause", 7, -5530821534, language_code="en")
    assert paused.toast == "На паузі"
    assert paused.edit is not None
    assert "Твої завдання стеження" in paused.edit.text
    asked = await _tap(callbacks, paused.edit, "ask", 7, -5530821534, language_code="en")
    assert asked.edit is not None
    assert "Скасувати стеження за" in asked.edit.text
    assert "Cancel the watch" not in asked.edit.text


@pytest.mark.asyncio
async def test_watch_callbacks_use_saved_english(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    await users.set_preferred_language(7, "en")
    service, _watches, _research, _sender = _service(sessions)
    callbacks = _callbacks(sessions, users, service)
    started = await service.start(
        turn(chat_type="supergroup", chat_id=-100, user_id=7, text="watch Frieren weekly"),
        query="Frieren",
        ambiguous=False,
        language="en",
    )
    weekly = await _tap(
        callbacks, started.watch_prompt.screen, "week", 7, -100, language_code="uk"
    )
    assert weekly.edit is not None
    assert "Confirm this watch." in weekly.edit.text
    saved = await _tap(callbacks, weekly.edit, "yes", 7, -100, language_code="uk")
    assert saved.edit is not None
    assert "Watch saved." in saved.edit.text


@pytest.mark.asyncio
async def test_group_watch_reply_keeps_later_setup_private(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    service, watches, _research, _sender = _service(sessions)
    started = await service.start(
        turn(chat_type="supergroup", chat_id=-100, user_id=7, text="стеж за Frieren"),
        query="Frieren",
        ambiguous=False,
        language="uk",
    )
    assert started.watch_prompt is not None
    assert started.watch_prompt.private_in_group is True
    task = (await watches.list_for_owner(7))[0]
    pending = PostgresPendingActionRepository(sessions)
    reply = await pending.add(
        kind="watch_schedule",
        chat_id=-100,
        owner_user_id=7,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        payload={"task_id": task.id, "language": "uk", "reply": True},
        prompt_message_id=44,
    )
    answered = await service.handle_reply(
        turn(
            chat_type="supergroup",
            chat_id=-100,
            user_id=7,
            text="щотижня",
            reply_to_message_id=44,
        ),
        reply,
        "uk",
    )
    assert answered.watch_prompt is not None
    assert answered.watch_prompt.private_in_group is True
    assert "Підтверди стеження." in answered.watch_prompt.screen.text


@pytest.mark.asyncio
async def test_stale_clarification_buttons_stop_after_subject_is_locked(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    anime = FakeAnimeMany(
        [
            {"title": "Sousou no Frieren"},
            {"title": "Frieren: Beyond Journey's End"},
        ]
    )
    service, watches, _research, _sender = _service(sessions, anime=anime)
    callbacks = _callbacks(sessions, users, service)
    started = await service.start(
        turn(
            chat_type="supergroup",
            chat_id=-100,
            user_id=7,
            text="Юко, стеж за Frieren",
            language_code="en",
        ),
        query="Frieren",
        ambiguous=True,
        language="uk",
    )
    assert started.watch_prompt is not None
    leftover = [
        (token, verb)
        for token, verb in _tokens(started.watch_prompt.screen)
        if verb in {"pick", "type"}
    ]
    picked = await _tap(
        callbacks, started.watch_prompt.screen, "pick", 7, -100, language_code="en"
    )
    assert picked.edit is not None
    assert "Як часто перевіряти?" in picked.edit.text
    task = (await watches.list_for_owner(7))[0]
    locked = task.subject
    assert task.status == "awaiting_schedule"
    pending = PostgresPendingActionRepository(sessions)
    for token, verb in leftover:
        action = await pending.get(token)
        assert action is not None
        assert action.consumed_at is not None
        stale = await callbacks.handle(
            f"cb:{token}:{verb}", 7, chat_id=-100, language_code="en"
        )
        assert stale.alert is True
        assert stale.edit is None
        assert stale.prompt is None
        assert "точну назву" not in (stale.toast or "")
        assert "exact name" not in (stale.toast or "").lower()
    stored = await watches.get(task.id)
    assert stored is not None
    assert stored.status == "awaiting_schedule"
    assert stored.subject == locked
    open_clarify = await pending.list_open_for_owner(7, kind="watch_candidate")
    assert open_clarify == []
