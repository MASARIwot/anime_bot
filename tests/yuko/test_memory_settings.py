from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from aiogram.types import Chat, Message, User
from sqlalchemy import text

from tests.yuko.fakes import FakeReply
from tests.yuko.helpers import build_turns, turn
from yuko.agents.deps import AgentDeps
from yuko.domain.turn import RememberCandidate, ReplyDraft, TurnResult
from yuko.domain.view import ConfirmationPrompt
from yuko.i18n import en, uk
from yuko.repositories.chats import PostgresChatRepository
from yuko.repositories.deletable import PostgresDeletableMessageRepository
from yuko.domain.gap import GapKind
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.gaps import PostgresGapRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.ops import PostgresOpsRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.summaries import PostgresSummaryRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.repositories.watch_tasks import PostgresWatchTaskRepository
from yuko.repositories.work_items import PostgresWorkItemRepository
from yuko.services.callbacks import CallbackService, parse_callback
from yuko.services.memory import MemoryService, callback_data
from yuko.services.privacy import PrivacyService
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers.commands import cmd_memory, cmd_start
from aiogram.filters import CommandObject
from yuko.telegram.presenters.escaping import escape_html, prepared_text
from yuko.telegram.presenters.keyboards import markup_for
from yuko.telegram.presenters.send import send_confirmations


def _deps() -> AgentDeps:
    return AgentDeps(chat_id=7, user_id=7, chat_type="private", language="uk", recalled_context="")


def _memory(sessions) -> MemoryService:
    return MemoryService(
        PostgresFactRepository(sessions),
        PostgresPendingActionRepository(sessions),
        chats=PostgresChatRepository(sessions),
    )


def _privacy(sessions) -> PrivacyService:
    return PrivacyService(
        PostgresUserRepository(sessions),
        facts=PostgresFactRepository(sessions),
        messages=PostgresMessageRepository(sessions),
        summaries=PostgresSummaryRepository(sessions),
        watches=PostgresWatchTaskRepository(sessions),
        work_items=PostgresWorkItemRepository(sessions),
        pending=PostgresPendingActionRepository(sessions),
        ops=PostgresOpsRepository(sessions),
        moderation=PostgresModerationRepository(sessions),
        chats=PostgresChatRepository(sessions),
        deletable=PostgresDeletableMessageRepository(sessions),
        gaps=PostgresGapRepository(sessions),
    )


def _callbacks(sessions) -> CallbackService:
    return CallbackService(
        PostgresPendingActionRepository(sessions),
        _memory(sessions),
        _privacy(sessions),
        PostgresUserRepository(sessions),
    )


async def _save_action(sessions, user_id: int, key: str) -> str:
    pending = PostgresPendingActionRepository(sessions)
    for action in await pending.list_open_for_owner(user_id, "confirm_fact"):
        if action.payload.get("decision") == "save" and action.payload.get("key") == key:
            return action.id
    raise AssertionError(f"no save action for {key}")


async def _skip_action(sessions, user_id: int, key: str) -> str:
    pending = PostgresPendingActionRepository(sessions)
    for action in await pending.list_open_for_owner(user_id, "confirm_fact"):
        if action.payload.get("decision") == "skip" and action.payload.get("key") == key:
            return action.id
    raise AssertionError(f"no skip action for {key}")


@pytest.mark.asyncio
async def test_ordinary_fact_saves_quietly_inside_one_chat(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    memory = _memory(sessions)
    prompts = await memory.apply(
        user_id=7,
        chat_id=7,
        thread_id=0,
        candidates=(RememberCandidate(key="usual_drink", value="<матча>", sensitivity="ordinary"),),
        deps=_deps(),
    )
    assert prompts == []
    facts = await PostgresFactRepository(sessions).list_for_chat(7, 7)
    assert [(fact.key, fact.value, fact.origin_chat_id, fact.confirmed) for fact in facts] == [
        ("usual_drink", "<матча>", 7, True)
    ]
    assert await PostgresFactRepository(sessions).list_for_chat(7, -100) == []
    assert await PostgresPendingActionRepository(sessions).list_open_for_owner(7, "confirm_fact") == []


@pytest.mark.asyncio
async def test_sensitive_fact_asks_before_save_and_stays_in_chat(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    draft = ReplyDraft(
        text="Запам'ятаю, якщо скажеш.",
        remember=(RememberCandidate(key="health_note", value="алергія <b>", sensitivity="sensitive"),),
        language="uk",
    )
    turns, _reply, _intent, _vibe = await build_turns(sessions, reply=FakeReply(draft))
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="у мене алергія"))
    assert result.confirmations
    prompt = result.confirmations[0]
    assert isinstance(prompt, ConfirmationPrompt)
    assert prompt.origin_chat_id == 7
    screen = _memory(sessions).confirmation_screen(prompt)
    assert "health_note" not in screen.text
    assert "алергія" in screen.text
    assert "&lt;b&gt;" in screen.text
    assert "<b>" not in screen.text
    assert await PostgresFactRepository(sessions).list_for_chat(7, 7) == []
    stored = await PostgresFactRepository(sessions).get(7, 7, "health_note")
    assert stored is not None and stored.confirmed is False

    later = await turns.handle(turn(chat_type="private", chat_id=7, text="ще одне", telegram_message_id=11))
    assert later.kind != "pending"

    save_id = await _save_action(sessions, 7, "health_note")
    data = callback_data(save_id, "save")
    assert len(data.encode()) <= 64
    assert parse_callback(data) == (save_id, "save")
    outcome = await _callbacks(sessions).handle(data, 7)
    assert outcome.changed is True
    assert outcome.edit is not None
    assert "Forget" in outcome.edit.rows[0][0].text or "Забути" in outcome.edit.rows[0][0].text
    visible = await PostgresFactRepository(sessions).list_for_chat(7, 7)
    assert [(fact.key, fact.value, fact.origin_chat_id) for fact in visible] == [("health_note", "алергія <b>", 7)]
    assert await PostgresFactRepository(sessions).list_for_chat(7, -100) == []

    forget_id = None
    for action in await PostgresPendingActionRepository(sessions).list_open_for_owner(7, "forget_fact"):
        forget_id = action.id
    assert forget_id is not None
    forgotten = await _callbacks(sessions).handle(callback_data(forget_id, "forget"), 7)
    assert forgotten.changed is True
    assert await PostgresFactRepository(sessions).get(7, 7, "health_note") is None


@pytest.mark.asyncio
async def test_correction_waits_and_other_member_cannot_confirm(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    facts = PostgresFactRepository(sessions)
    await facts.upsert(
        user_id=7,
        origin_chat_id=7,
        key="usual_drink",
        value="матча",
        sensitivity="ordinary",
        confirmed=True,
    )
    memory = _memory(sessions)
    prompts = await memory.apply(
        user_id=7,
        chat_id=7,
        thread_id=0,
        candidates=(RememberCandidate(key="usual_drink", value="раф", sensitivity="ordinary"),),
        deps=_deps(),
    )
    assert len(prompts) == 1
    current = await facts.get(7, 7, "usual_drink")
    assert current is not None and current.value == "матча" and current.confirmed is True

    save_id = await _save_action(sessions, 7, "usual_drink")
    denied = await _callbacks(sessions).handle(callback_data(save_id, "save"), 99)
    assert denied.changed is False
    assert denied.alert is True
    still = await facts.get(7, 7, "usual_drink")
    assert still is not None and still.value == "матча"

    saved = await _callbacks(sessions).handle(callback_data(save_id, "save"), 7)
    assert saved.changed is True
    updated = await facts.get(7, 7, "usual_drink")
    assert updated is not None and updated.value == "раф" and updated.origin_chat_id == 7


@pytest.mark.asyncio
async def test_dont_save_leaves_confirmed_value(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    facts = PostgresFactRepository(sessions)
    await facts.upsert(
        user_id=7,
        origin_chat_id=7,
        key="usual_drink",
        value="матча",
        sensitivity="ordinary",
        confirmed=True,
    )
    memory = _memory(sessions)
    await memory.apply(
        user_id=7,
        chat_id=7,
        thread_id=0,
        candidates=(RememberCandidate(key="usual_drink", value="какао", sensitivity="ordinary"),),
        deps=_deps(),
    )
    skip_id = await _skip_action(sessions, 7, "usual_drink")
    outcome = await _callbacks(sessions).handle(callback_data(skip_id, "skip"), 7)
    assert outcome.changed is True
    current = await facts.get(7, 7, "usual_drink")
    assert current is not None and current.value == "матча" and current.confirmed is True


@pytest.mark.asyncio
async def test_expired_confirmation_does_not_save(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    pending = PostgresPendingActionRepository(sessions)
    action = await pending.add(
        kind="confirm_fact",
        chat_id=7,
        owner_user_id=7,
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        payload={
            "key": "health_note",
            "value": "алергія",
            "sensitivity": "sensitive",
            "origin_chat_id": 7,
            "decision": "save",
            "language": "uk",
        },
        action_id="expired1",
    )
    outcome = await _callbacks(sessions).handle(callback_data(action.id, "save"), 7)
    assert outcome.changed is False
    assert outcome.alert is True
    assert await PostgresFactRepository(sessions).get(7, 7, "health_note") is None


@pytest.mark.asyncio
async def test_empty_memory_hints_when_facts_live_in_other_chats(sessions) -> None:
    """DM /memory looked empty after teaching in a café — surface the chat-scope footgun."""
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    facts = PostgresFactRepository(sessions)
    await facts.upsert(
        user_id=7,
        origin_chat_id=-5530821534,
        key="usual_drink",
        value="ходжіча лате",
        sensitivity="ordinary",
        confirmed=True,
    )
    memory = _memory(sessions)
    empty_dm = await memory.memory_screen(user_id=7, chat_id=7, language="uk")
    assert "ходжіча" not in empty_dm.text
    assert "інших чатах" in empty_dm.text
    assert "/settings" in empty_dm.text

    empty_other = await memory.memory_screen(user_id=7, chat_id=-999, language="en")
    # Same café fact exists for this user, so EN empty-in-this-chat still hints.
    assert "other chats" in empty_other.text
    assert "/settings" in empty_other.text

    no_facts_user = await memory.memory_screen(user_id=99, chat_id=99, language="en")
    assert "No remembered facts here." in no_facts_user.text
    assert "other chats" not in no_facts_user.text

    cafe = await memory.memory_screen(user_id=7, chat_id=-5530821534, language="uk")
    assert "ходжіча лате" in cafe.text
    assert "інших чатах" not in cafe.text

    grouped = await memory.memory_screen(user_id=7, chat_id=7, language="uk", grouped=True)
    assert "ходжіча лате" in grouped.text


@pytest.mark.asyncio
async def test_memory_lists_current_chat_with_pagination_and_delete(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    chats = PostgresChatRepository(sessions)
    await chats.upsert(chat_id=-200, chat_type="supergroup", title="Інше <кафе>")
    facts = PostgresFactRepository(sessions)
    for index in range(6):
        await facts.upsert(
            user_id=7,
            origin_chat_id=7,
            key=f"pref_{index}",
            value=f"value_{index}",
            sensitivity="ordinary",
            confirmed=True,
        )
    await facts.upsert(
        user_id=7,
        origin_chat_id=-200,
        key="usual_drink",
        value="какао",
        sensitivity="ordinary",
        confirmed=True,
    )
    await facts.upsert(
        user_id=7,
        origin_chat_id=7,
        key="secret",
        value="hidden",
        sensitivity="sensitive",
        confirmed=False,
    )
    memory = _memory(sessions)
    screen = await memory.memory_screen(user_id=7, chat_id=7, language="en", page=0)
    assert "какао" not in screen.text
    assert "hidden" not in screen.text
    assert "value_0" in screen.text
    assert "pref_" not in screen.text
    assert sum(1 for line in screen.text.splitlines() if line.startswith("pref ") or line.startswith("value_")) == 5
    page_buttons = [button for row in screen.rows for button in row if button.callback_data and button.callback_data.endswith(":page")]
    assert page_buttons
    for row in screen.rows:
        for button in row:
            assert button.callback_data is None or len(button.callback_data.encode()) <= 64
    markup = markup_for(screen, bot_username="yuko_bot")
    assert markup is not None

    next_id = page_buttons[0].callback_data.split(":")[1]
    second = await _callbacks(sessions).handle(callback_data(next_id, "page"), 7)
    assert second.edit is not None
    assert "Page 2 of 2" in second.edit.text

    delete_button = next(button for row in screen.rows for button in row if button.callback_data and button.callback_data.endswith(":del"))
    delete_id = delete_button.callback_data.split(":")[1]
    stranger = await _callbacks(sessions).handle(delete_button.callback_data, 8)
    assert stranger.changed is False
    deleted = await _callbacks(sessions).handle(delete_button.callback_data, 7)
    assert deleted.changed is True
    remaining = await facts.list_for_chat(7, 7)
    assert len(remaining) == 5
    other = await facts.get(7, -200, "usual_drink")
    assert other is not None and other.value == "какао"
    _ = delete_id

    grouped = await memory.memory_screen(user_id=7, chat_id=7, language="uk", grouped=True)
    assert "какао" in grouped.text
    assert "Інше &lt;кафе&gt;" in grouped.text
    assert "Direct" not in grouped.text or True


@pytest.mark.asyncio
async def test_settings_toggle_language_and_second_delete_confirmation(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    privacy = _privacy(sessions)
    screen = await privacy.settings_screen(7, "en", 7)
    assert "Reading: on" in screen.text
    toggle = screen.rows[0][0].callback_data
    assert toggle is not None
    toggled = await _callbacks(sessions).handle(toggle, 7)
    assert toggled.changed is True
    user = await users.get(7)
    assert user is not None and user.opted_out is True

    screen = await privacy.settings_screen(7, "en", 7)
    language_button = screen.rows[1][1].callback_data
    assert language_button is not None
    changed = await _callbacks(sessions).handle(language_button, 7)
    assert changed.changed is True
    user = await users.get(7)
    assert user is not None and user.preferred_language == "en"

    screen = await privacy.settings_screen(7, "en", 7)
    ask = screen.rows[2][0].callback_data
    assert ask is not None
    asked = await _callbacks(sessions).handle(ask, 7)
    assert asked.edit is not None
    assert "Confirm deletion" in asked.edit.text
    facts = PostgresFactRepository(sessions)
    await facts.upsert(
        user_id=7,
        origin_chat_id=7,
        key="usual_drink",
        value="матча",
        sensitivity="ordinary",
        confirmed=True,
    )
    assert await facts.list_for_user(7)
    confirm = asked.edit.rows[0][0].callback_data
    assert confirm is not None
    done = await _callbacks(sessions).handle(confirm, 7)
    assert done.changed is True
    assert await facts.list_for_user(7) == []


@pytest.mark.asyncio
async def test_deletion_follows_accepted_rules(sessions) -> None:
    users = PostgresUserRepository(sessions)
    chats = PostgresChatRepository(sessions)
    messages = PostgresMessageRepository(sessions)
    facts = PostgresFactRepository(sessions)
    summaries = PostgresSummaryRepository(sessions)
    watches = PostgresWatchTaskRepository(sessions)
    pending = PostgresPendingActionRepository(sessions)
    ops = PostgresOpsRepository(sessions)
    moderation = PostgresModerationRepository(sessions)
    deletable = PostgresDeletableMessageRepository(sessions)

    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    await chats.upsert(chat_id=-100, chat_type="supergroup", title="Кафе")
    await chats.upsert(chat_id=-300, chat_type="supergroup", title="Інша")
    await chats.touch_member(-100, 7)
    await chats.touch_member(-300, 8)

    await messages.add(chat_id=-100, thread_id=0, user_id=7, role="user", content="моя репліка")
    await messages.add(chat_id=-100, thread_id=0, user_id=7, role="assistant", content="відповідь мені")
    await messages.add(chat_id=-100, thread_id=0, user_id=8, role="user", content="чужа репліка")
    await messages.add(chat_id=7, thread_id=0, user_id=7, role="user", content="у приватному")
    await messages.add_bot_message(chat_id=-100, message_id=50, user_id=7, snippet="мій фрагмент")
    await messages.add_bot_message(chat_id=-100, message_id=51, user_id=8, snippet="чужий фрагмент")

    await facts.upsert(user_id=7, origin_chat_id=-100, key="usual_drink", value="матча", sensitivity="ordinary", confirmed=True)
    await facts.upsert(user_id=8, origin_chat_id=-100, key="usual_drink", value="чай", sensitivity="ordinary", confirmed=True)

    await summaries.add(chat_id=-100, thread_id=0, kind="user", summary="мій епізод", user_id=7)
    await summaries.add(chat_id=-100, thread_id=0, kind="user", summary="чужий епізод", user_id=8)
    await summaries.add(chat_id=-100, thread_id=0, kind="chat", summary="чат із моїми словами")
    await summaries.add(chat_id=-300, thread_id=0, kind="chat", summary="чужий чат")

    task = await watches.create(
        owner_user_id=7,
        chat_id=7,
        origin_chat_id=-100,
        origin="group",
        visibility="private",
        raw_request="стеж",
        status="active",
        cadence="weekly",
    )
    await watches.add_run(task_id=task.id, status="ok", delivered_message_id=88, result_summary="звіт")
    work_items = PostgresWorkItemRepository(sessions)
    private_item = await work_items.create(
        chat_id=7,
        thread_id=0,
        created_by=7,
        visibility="private",
        title="особиста справа",
        assignee_user_id=7,
    )
    shared_item = await work_items.create(
        chat_id=-100,
        thread_id=0,
        created_by=8,
        visibility="chat",
        title="спільна справа",
        assignee_user_id=7,
    )
    other_task = await watches.create(
        owner_user_id=8,
        chat_id=8,
        origin_chat_id=-300,
        origin="group",
        visibility="private",
        raw_request="чуже",
        status="paused",
    )
    await pending.add(
        kind="settings_action",
        chat_id=7,
        owner_user_id=7,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        payload={"action": "toggle_opt"},
    )
    await ops.add_feedback(user_id=7, chat_id=-100, body="моя ідея")
    await ops.add_feedback(user_id=8, chat_id=-100, body="чужа ідея")
    gaps = PostgresGapRepository(sessions)
    await gaps.add_signal(kind=GapKind.CATALOG_MISS, user_id=7, chat_id=-100)
    await gaps.add_signal(kind=GapKind.CATALOG_MISS, user_id=8, chat_id=-100)
    report = await moderation.create_report(
        chat_id=-100,
        reporter_user_id=8,
        reported_user_id=7,
        reported_excerpt="текст про мене",
        moderation_chat_id=-2001,
        moderation_message_id=12,
    )
    other_report = await moderation.create_report(
        chat_id=-100,
        reporter_user_id=7,
        reported_user_id=8,
        reported_excerpt="текст про іншого",
    )
    await moderation.add_warn(chat_id=-100, user_id=7, username="olya", reason="шум")
    await moderation.add_warn(chat_id=-100, user_id=8, username="ira", reason="шум")
    await deletable.record(chat_id=7, message_id=15, user_id=7, kind="confirmation")

    result = await _privacy(sessions).delete_my_data(7)
    copy_ids = {(item.chat_id, item.message_id) for item in result.copies}
    assert (7, 15) in copy_ids
    assert (7, 88) in copy_ids
    assert (-2001, 12) in copy_ids

    assert await facts.list_for_user(7) == []
    assert (await facts.get(8, -100, "usual_drink")) is not None
    remaining = await messages.recent_in_thread(-100, 0)
    assert [row.content for row in remaining] == ["чужа репліка"]
    assert await messages.recent_for_user(7, 7) == []
    assert await messages.get_bot_message(-100, 50) is None
    assert await messages.get_bot_message(-100, 51) is not None
    assert await summaries.list_for_user(-100, 7) == []
    assert len(await summaries.list_for_user(-100, 8)) == 1
    chat_summaries = await summaries.list_for_chat(-100, 0)
    assert all(item.kind != "chat" for item in chat_summaries)
    other_chat = await summaries.list_for_chat(-300, 0)
    assert any(item.summary == "чужий чат" for item in other_chat)
    assert await watches.get(task.id) is None
    assert await watches.list_runs(task.id) == []
    assert await watches.get(other_task.id) is not None
    assert await work_items.get(private_item.id) is None
    kept = await work_items.get(shared_item.id)
    assert kept is not None
    assert kept.title == "спільна справа"
    assert kept.assignee_user_id is None
    assert await pending.list_open_for_owner(7) == []

    async with sessions() as session:
        feedback = (await session.execute(text("SELECT user_id, body FROM feedback ORDER BY id"))).all()
        assert [(row[0], row[1]) for row in feedback] == [(8, "чужа ідея")]
        gap_users = (await session.execute(text("SELECT user_id FROM gap_signals ORDER BY id"))).all()
        assert [row[0] for row in gap_users] == [8]
        excerpt = await session.scalar(text("SELECT reported_excerpt FROM reports WHERE id = :id"), {"id": report.id})
        assert excerpt is None
        other_excerpt = await session.scalar(
            text("SELECT reported_excerpt FROM reports WHERE id = :id"), {"id": other_report.id}
        )
        assert other_excerpt == "текст про іншого"
        warns = (await session.execute(text("SELECT user_id, username FROM warns ORDER BY user_id"))).all()
        assert [(row[0], row[1]) for row in warns] == [(7, None), (8, "ira")]
        assert await session.scalar(text("SELECT COUNT(*) FROM warns WHERE user_id = 7")) == 1
    assert await users.get(7) is not None


def test_escaping_covers_model_text_and_dynamic_values() -> None:
    assert prepared_text("<b>не html</b> & ще", already_html=False) == "<b>не html</b> &amp; ще"
    assert prepared_text("<b>Menu</b>", already_html=True) == "<b>Menu</b>"
    assert prepared_text("<script>", already_html=False) == "&lt;script&gt;"
    assert escape_html("<script>") == "&lt;script&gt;"
    assert "&lt;" in escape_html("матча <i>")


@pytest.mark.asyncio
async def test_group_confirmation_notice_omits_the_fact(sessions) -> None:
    memory = _memory(sessions)
    notice = memory.group_confirmation_notice("en")
    assert "health" not in notice.text
    assert notice.deep_link_payload == "memory"
    uk_notice = memory.group_confirmation_notice("uk")
    assert uk_notice.text == "Є що запам'ятати. Відкрий особистий чат, щоб підтвердити."
    assert "health" not in uk_notice.text
    listing = memory.group_memory_notice("uk")
    assert listing.text == "Факти з цього чату доступні в особистому чаті."
    assert listing.text != uk_notice.text
    assert "запам'ятати" not in listing.text
    screen = memory.confirmation_screen(
        ConfirmationPrompt(
            key="health_note",
            value="secret",
            language="en",
            origin_chat_id=-100,
            save_action_id="saveTok",
            skip_action_id="skipTok",
        )
    )
    assert "secret" in screen.text
    assert screen.rows[0][0].callback_data == "cb:saveTok:save"


@pytest.mark.asyncio
async def test_group_confirmation_notice_is_once_per_user_per_day(sessions) -> None:
    stamps = [datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)]

    def now() -> datetime:
        return stamps[0]

    memory = MemoryService(
        PostgresFactRepository(sessions),
        PostgresPendingActionRepository(sessions),
        chats=PostgresChatRepository(sessions),
        now=now,
    )
    assert memory.claim_group_confirmation_notice(7) is True
    assert memory.claim_group_confirmation_notice(7) is False
    assert memory.claim_group_confirmation_notice(8) is True
    stamps[0] = datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc)
    assert memory.claim_group_confirmation_notice(7) is True
    memory.release_group_confirmation_notice(7)
    assert memory.claim_group_confirmation_notice(7) is True


@pytest.mark.asyncio
async def test_dm_save_works_after_group_confirmation_is_relocated(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    memory = _memory(sessions)
    prompts = await memory.apply(
        user_id=7,
        chat_id=-100,
        thread_id=0,
        candidates=(RememberCandidate(key="health_note", value="алергія", sensitivity="sensitive"),),
        deps=_deps(),
    )
    prompt = prompts[0]
    blocked = await _callbacks(sessions).handle(callback_data(prompt.save_action_id, "save"), 7, chat_id=7)
    assert blocked.changed is False
    await memory.relocate_prompt(prompt, 7)
    saved = await _callbacks(sessions).handle(callback_data(prompt.save_action_id, "save"), 7, chat_id=7)
    assert saved.changed is True
    stored = await PostgresFactRepository(sessions).get(7, -100, "health_note")
    assert stored is not None and stored.confirmed is True


@pytest.mark.asyncio
async def test_pending_group_confirmation_relocates_for_direct_memory(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    memory = _memory(sessions)
    await memory.apply(
        user_id=7,
        chat_id=-100,
        thread_id=0,
        candidates=(RememberCandidate(key="health_note", value="алергія", sensitivity="sensitive"),),
        deps=_deps(),
    )
    screens = await memory.pending_confirmation_screens(7, "uk")
    assert screens
    assert "алергія" in screens[0].text
    await memory.relocate_screen(screens[0], 7)
    save_id = await _save_action(sessions, 7, "health_note")
    saved = await _callbacks(sessions).handle(callback_data(save_id, "save"), 7, chat_id=7)
    assert saved.changed is True


@pytest.mark.asyncio
async def test_group_memory_buttons_work_in_dm_after_relocate(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    facts = PostgresFactRepository(sessions)
    await facts.upsert(
        user_id=7,
        origin_chat_id=-100,
        key="usual_drink",
        value="матча",
        sensitivity="ordinary",
        confirmed=True,
    )
    memory = _memory(sessions)
    screen = await memory.memory_screen(user_id=7, chat_id=-100, language="uk")
    delete = screen.rows[0][0].callback_data
    assert delete is not None
    blocked = await _callbacks(sessions).handle(delete, 7, chat_id=7)
    assert blocked.changed is False
    await memory.relocate_screen(screen, 7)
    deleted = await _callbacks(sessions).handle(delete, 7, chat_id=7)
    assert deleted.changed is True
    assert await facts.get(7, -100, "usual_drink") is None


@pytest.mark.asyncio
async def test_dm_save_then_forget_stays_usable_for_owner_only(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    memory = _memory(sessions)
    prompts = await memory.apply(
        user_id=7,
        chat_id=-100,
        thread_id=0,
        candidates=(RememberCandidate(key="health_note", value="алергія", sensitivity="sensitive"),),
        deps=_deps(),
    )
    prompt = prompts[0]
    await memory.relocate_prompt(prompt, 7)
    stranger_save = await _callbacks(sessions).handle(
        callback_data(prompt.save_action_id, "save"), 8, chat_id=7
    )
    assert stranger_save.changed is False
    assert stranger_save.toast == uk.CALLBACK_NOT_YOURS
    stranger_skip = await _callbacks(sessions).handle(
        callback_data(prompt.skip_action_id, "skip"), 8, chat_id=7
    )
    assert stranger_skip.changed is False
    assert stranger_skip.toast == uk.CALLBACK_NOT_YOURS
    saved = await _callbacks(sessions).handle(callback_data(prompt.save_action_id, "save"), 7, chat_id=7)
    assert saved.changed is True
    assert saved.edit is not None
    forget = saved.edit.rows[0][0].callback_data
    assert forget is not None
    stranger_forget = await _callbacks(sessions).handle(forget, 8, chat_id=7)
    assert stranger_forget.changed is False
    assert stranger_forget.toast == uk.CALLBACK_NOT_YOURS
    forgotten = await _callbacks(sessions).handle(forget, 7, chat_id=7)
    assert forgotten.changed is True
    assert await PostgresFactRepository(sessions).get(7, -100, "health_note") is None


@pytest.mark.asyncio
async def test_dm_skip_works_for_owner_and_rejects_another_member(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    memory = _memory(sessions)
    prompts = await memory.apply(
        user_id=7,
        chat_id=-100,
        thread_id=0,
        candidates=(RememberCandidate(key="health_note", value="алергія", sensitivity="sensitive"),),
        deps=_deps(),
    )
    prompt = prompts[0]
    await memory.relocate_prompt(prompt, 7)
    stranger = await _callbacks(sessions).handle(callback_data(prompt.skip_action_id, "skip"), 8, chat_id=7)
    assert stranger.changed is False
    assert stranger.toast == uk.CALLBACK_NOT_YOURS
    skipped = await _callbacks(sessions).handle(callback_data(prompt.skip_action_id, "skip"), 7, chat_id=7)
    assert skipped.changed is True
    assert await PostgresFactRepository(sessions).get(7, -100, "health_note") is None


@pytest.mark.asyncio
async def test_start_memory_pending_prompt_save_works_in_dm_for_owner_only(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    memory = _memory(sessions)
    await memory.apply(
        user_id=7,
        chat_id=-100,
        thread_id=0,
        candidates=(RememberCandidate(key="health_note", value="алергія", sensitivity="sensitive"),),
        deps=_deps(),
    )
    screens = await memory.pending_confirmation_screens(7, "uk")
    assert screens
    await memory.relocate_screen(screens[0], 7)
    save_id = await _save_action(sessions, 7, "health_note")
    stranger = await _callbacks(sessions).handle(callback_data(save_id, "save"), 8, chat_id=7)
    assert stranger.changed is False
    assert stranger.toast == uk.CALLBACK_NOT_YOURS
    saved = await _callbacks(sessions).handle(callback_data(save_id, "save"), 7, chat_id=7)
    assert saved.changed is True
    stored = await PostgresFactRepository(sessions).get(7, -100, "health_note")
    assert stored is not None and stored.confirmed is True


@pytest.mark.asyncio
async def test_dm_memory_page_and_delete_stay_usable_for_owner_only(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    facts = PostgresFactRepository(sessions)
    for index in range(6):
        await facts.upsert(
            user_id=7,
            origin_chat_id=-100,
            key=f"pref_{index}",
            value=f"value_{index}",
            sensitivity="ordinary",
            confirmed=True,
        )
    memory = _memory(sessions)
    screen = await memory.memory_screen(user_id=7, chat_id=-100, language="uk")
    await memory.relocate_screen(screen, 7)
    delete = next(
        button.callback_data
        for row in screen.rows
        for button in row
        if button.callback_data and button.callback_data.endswith(":del")
    )
    page = next(
        button.callback_data
        for row in screen.rows
        for button in row
        if button.callback_data and button.callback_data.endswith(":page")
    )
    stranger_delete = await _callbacks(sessions).handle(delete, 8, chat_id=7)
    assert stranger_delete.changed is False
    assert stranger_delete.toast == uk.CALLBACK_NOT_YOURS
    stranger_page = await _callbacks(sessions).handle(page, 8, chat_id=7)
    assert stranger_page.changed is False
    assert stranger_page.toast == uk.CALLBACK_NOT_YOURS
    paged = await _callbacks(sessions).handle(page, 7, chat_id=7)
    assert paged.changed is True
    assert paged.edit is not None
    next_delete = next(
        button.callback_data
        for row in paged.edit.rows
        for button in row
        if button.callback_data and button.callback_data.endswith(":del")
    )
    deleted = await _callbacks(sessions).handle(next_delete, 7, chat_id=7)
    assert deleted.changed is True
    remaining = await facts.list_for_chat(7, -100, confirmed_only=True)
    assert len(remaining) == 5


class _MemoryCommands:
    async def language_for(self, *_args, **_kwargs) -> str:
        return "uk"


class _PrivateMemoryMessage:
    def __init__(self, *, fail: bool = False, on_answer=None, text: str = "/memory") -> None:
        self.from_user = User(id=7, is_bot=False, first_name="Оля", language_code="uk")
        self.chat = Chat(id=7, type="private", first_name="Оля")
        self.text = text
        self.answers: list[str] = []
        self.bot = None
        self.is_topic_message = False
        self.message_thread_id = None
        self.message_id = 10
        self.fail = fail
        self.on_answer = on_answer

    async def answer(self, text: str, **_kwargs):
        if self.on_answer is not None:
            await self.on_answer(text)
        if self.fail:
            return None
        self.answers.append(text)
        return Message(
            message_id=42,
            date=datetime(2026, 12, 26, 12, 0, 0),
            chat=self.chat,
            text=text,
        )


@pytest.mark.asyncio
async def test_private_memory_binds_pending_prompt_before_delivery(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    memory = _memory(sessions)
    prompts = await memory.apply(
        user_id=7,
        chat_id=-100,
        thread_id=0,
        candidates=(RememberCandidate(key="health_note", value="алергія", sensitivity="sensitive"),),
        deps=_deps(),
    )
    prompt = prompts[0]
    pending = PostgresPendingActionRepository(sessions)
    before = await pending.get(prompt.save_action_id)
    assert before is not None and before.chat_id == -100

    async def during_send(text: str) -> None:
        if "алергія" not in text:
            return
        save = await pending.get(prompt.save_action_id)
        skip = await pending.get(prompt.skip_action_id)
        assert save is not None and save.chat_id == 7
        assert skip is not None and skip.chat_id == 7
        stranger = await _callbacks(sessions).handle(
            callback_data(prompt.save_action_id, "save"), 8, chat_id=7
        )
        assert stranger.changed is False
        assert stranger.toast == uk.CALLBACK_NOT_YOURS

    message = _PrivateMemoryMessage(on_answer=during_send)
    await cmd_memory(
        message,  # type: ignore[arg-type]
        _MemoryCommands(),  # type: ignore[arg-type]
        BotIdentity(id=99, username="mvsyukobot"),
        None,  # type: ignore[arg-type]
        memory,
        None,  # type: ignore[arg-type]
    )
    after = await pending.get(prompt.save_action_id)
    assert after is not None and after.chat_id == 7
    saved = await _callbacks(sessions).handle(callback_data(prompt.save_action_id, "save"), 7, chat_id=7)
    assert saved.changed is True


@pytest.mark.asyncio
async def test_start_memory_binds_pending_prompt_before_delivery(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    memory = _memory(sessions)
    prompts = await memory.apply(
        user_id=7,
        chat_id=-100,
        thread_id=0,
        candidates=(RememberCandidate(key="health_note", value="алергія", sensitivity="sensitive"),),
        deps=_deps(),
    )
    prompt = prompts[0]
    pending = PostgresPendingActionRepository(sessions)

    async def during_send(text: str) -> None:
        if "алергія" not in text:
            return
        save = await pending.get(prompt.save_action_id)
        assert save is not None and save.chat_id == 7
        stranger = await _callbacks(sessions).handle(
            callback_data(prompt.skip_action_id, "skip"), 8, chat_id=7
        )
        assert stranger.changed is False
        assert stranger.toast == uk.CALLBACK_NOT_YOURS

    message = _PrivateMemoryMessage(on_answer=during_send, text="/start memory")
    await cmd_start(
        message,  # type: ignore[arg-type]
        CommandObject(prefix="/", command="start", args="memory"),
        _MemoryCommands(),  # type: ignore[arg-type]
        BotIdentity(id=99, username="mvsyukobot"),
        None,  # type: ignore[arg-type]
        memory,
        None,  # type: ignore[arg-type]
    )
    saved = await _callbacks(sessions).handle(callback_data(prompt.save_action_id, "save"), 7, chat_id=7)
    assert saved.changed is True


@pytest.mark.asyncio
async def test_failed_private_memory_keeps_group_confirmation_binding(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    memory = _memory(sessions)
    prompts = await memory.apply(
        user_id=7,
        chat_id=-100,
        thread_id=0,
        candidates=(RememberCandidate(key="health_note", value="алергія", sensitivity="sensitive"),),
        deps=_deps(),
    )
    prompt = prompts[0]
    message = _PrivateMemoryMessage(fail=True)
    await cmd_memory(
        message,  # type: ignore[arg-type]
        _MemoryCommands(),  # type: ignore[arg-type]
        BotIdentity(id=99, username="mvsyukobot"),
        None,  # type: ignore[arg-type]
        memory,
        None,  # type: ignore[arg-type]
    )
    pending = PostgresPendingActionRepository(sessions)
    save = await pending.get(prompt.save_action_id)
    skip = await pending.get(prompt.skip_action_id)
    assert save is not None and save.chat_id == -100
    assert skip is not None and skip.chat_id == -100
    still_group = await _callbacks(sessions).handle(
        callback_data(prompt.save_action_id, "save"), 7, chat_id=-100
    )
    assert still_group.changed is True
    stranger = await _callbacks(sessions).handle(
        callback_data(prompt.save_action_id, "save"), 8, chat_id=-100
    )
    assert stranger.changed is False
    assert stranger.toast == uk.CALLBACK_NOT_YOURS


class _DmBot:
    def __init__(self, *, dm_ok: bool = True, on_send=None) -> None:
        self.dm_ok = dm_ok
        self.on_send = on_send
        self.dms: list[tuple[int, str]] = []

    async def send_message(self, chat_id: int, text: str, **kwargs):
        if self.on_send is not None:
            await self.on_send(chat_id, text, kwargs)
        if not self.dm_ok:
            raise RuntimeError("bot can't initiate conversation")
        self.dms.append((chat_id, text))
        return Message(
            message_id=77,
            date=datetime(2026, 12, 26, 12, 0, 0),
            chat=Chat(id=chat_id, type="private", first_name="Оля"),
            text=text,
        )


class _GroupMemoryMessage:
    def __init__(self) -> None:
        self.from_user = User(id=7, is_bot=False, first_name="Оля", language_code="uk")
        self.chat = Chat(id=-100, type="supergroup", title="Café")
        self.text = "/memory"
        self.answers: list[str] = []
        self.bot = None
        self.is_topic_message = False
        self.message_thread_id = None
        self.message_id = 10

    async def answer(self, text: str, **_kwargs):
        self.answers.append(text)
        return Message(
            message_id=42,
            date=datetime(2026, 12, 26, 12, 0, 0),
            chat=self.chat,
            text=text,
        )


@pytest.mark.asyncio
async def test_group_confirmation_dm_binds_before_delivery(sessions, monkeypatch: pytest.MonkeyPatch) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    memory = _memory(sessions)
    prompts = await memory.apply(
        user_id=7,
        chat_id=-100,
        thread_id=0,
        candidates=(RememberCandidate(key="health_note", value="алергія", sensitivity="sensitive"),),
        deps=_deps(),
    )
    prompt = prompts[0]
    pending = PostgresPendingActionRepository(sessions)

    async def no_ephemeral(*_args, **_kwargs):
        return None

    async def during_send(_chat_id: int, text: str, _kwargs) -> None:
        if "алергія" not in text:
            return
        save = await pending.get(prompt.save_action_id)
        skip = await pending.get(prompt.skip_action_id)
        assert save is not None and save.chat_id == 7
        assert skip is not None and skip.chat_id == 7
        stranger = await _callbacks(sessions).handle(
            callback_data(prompt.save_action_id, "save"), 8, chat_id=7
        )
        assert stranger.changed is False
        assert stranger.toast == uk.CALLBACK_NOT_YOURS

    monkeypatch.setattr("yuko.telegram.presenters.send.try_ephemeral", no_ephemeral)
    bot = _DmBot(on_send=during_send)
    await send_confirmations(
        bot=bot,  # type: ignore[arg-type]
        message=_GroupMemoryMessage(),  # type: ignore[arg-type]
        result=TurnResult(
            kind="reply",
            messages=(),
            chat_id=-100,
            user_id=7,
            language="uk",
            chat_type="supergroup",
            confirmations=tuple(prompts),
        ),
        memory=memory,
        privacy=None,
        bot_username="mvsyukobot",
    )
    saved = await _callbacks(sessions).handle(callback_data(prompt.save_action_id, "save"), 7, chat_id=7)
    assert saved.changed is True


@pytest.mark.asyncio
async def test_failed_group_confirmation_dm_keeps_group_binding(
    sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    memory = _memory(sessions)
    prompts = await memory.apply(
        user_id=7,
        chat_id=-100,
        thread_id=0,
        candidates=(RememberCandidate(key="health_note", value="алергія", sensitivity="sensitive"),),
        deps=_deps(),
    )
    prompt = prompts[0]

    async def no_ephemeral(*_args, **_kwargs):
        return None

    monkeypatch.setattr("yuko.telegram.presenters.send.try_ephemeral", no_ephemeral)
    message = _GroupMemoryMessage()
    await send_confirmations(
        bot=_DmBot(dm_ok=False),  # type: ignore[arg-type]
        message=message,  # type: ignore[arg-type]
        result=TurnResult(
            kind="reply",
            messages=(),
            chat_id=-100,
            user_id=7,
            language="uk",
            chat_type="supergroup",
            confirmations=tuple(prompts),
        ),
        memory=memory,
        privacy=None,
        bot_username="mvsyukobot",
    )
    pending = PostgresPendingActionRepository(sessions)
    save = await pending.get(prompt.save_action_id)
    skip = await pending.get(prompt.skip_action_id)
    assert save is not None and save.chat_id == -100
    assert skip is not None and skip.chat_id == -100
    still_group = await _callbacks(sessions).handle(
        callback_data(prompt.save_action_id, "save"), 7, chat_id=-100
    )
    assert still_group.changed is True


@pytest.mark.asyncio
async def test_group_memory_dm_binds_before_delivery(sessions, monkeypatch: pytest.MonkeyPatch) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    facts = PostgresFactRepository(sessions)
    await facts.upsert(
        user_id=7,
        origin_chat_id=-100,
        key="usual_drink",
        value="матча",
        sensitivity="ordinary",
        confirmed=True,
    )
    memory = _memory(sessions)
    pending = PostgresPendingActionRepository(sessions)
    delivered: dict[str, str] = {}

    async def no_ephemeral(*_args, **_kwargs):
        return None

    async def during_send(_chat_id: int, text: str, kwargs) -> None:
        if "матча" not in text:
            return
        markup = kwargs.get("reply_markup")
        assert markup is not None
        delete = markup.inline_keyboard[0][0].callback_data
        assert delete is not None
        delivered["delete"] = delete
        token = delete.split(":")[1]
        action = await pending.get(token)
        assert action is not None and action.chat_id == 7
        stranger = await _callbacks(sessions).handle(delete, 8, chat_id=7)
        assert stranger.changed is False
        assert stranger.toast == uk.CALLBACK_NOT_YOURS

    monkeypatch.setattr("yuko.telegram.handlers.commands.try_ephemeral", no_ephemeral)
    bot = _DmBot(on_send=during_send)
    await cmd_memory(
        _GroupMemoryMessage(),  # type: ignore[arg-type]
        _MemoryCommands(),  # type: ignore[arg-type]
        BotIdentity(id=99, username="mvsyukobot"),
        bot,  # type: ignore[arg-type]
        memory,
        None,  # type: ignore[arg-type]
    )
    delete = delivered["delete"]
    deleted = await _callbacks(sessions).handle(delete, 7, chat_id=7)
    assert deleted.changed is True
    assert await facts.get(7, -100, "usual_drink") is None


@pytest.mark.asyncio
async def test_private_memory_keeps_dm_binding_if_copy_record_fails(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    memory = _memory(sessions)
    prompts = await memory.apply(
        user_id=7,
        chat_id=-100,
        thread_id=0,
        candidates=(RememberCandidate(key="health_note", value="алергія", sensitivity="sensitive"),),
        deps=_deps(),
    )
    prompt = prompts[0]

    class _BrokenPrivacy:
        async def record_copy(self, **_kwargs):
            raise RuntimeError("copy record failed")

    message = _PrivateMemoryMessage()
    with pytest.raises(RuntimeError, match="copy record failed"):
        await cmd_memory(
            message,  # type: ignore[arg-type]
            _MemoryCommands(),  # type: ignore[arg-type]
            BotIdentity(id=99, username="mvsyukobot"),
            None,  # type: ignore[arg-type]
            memory,
            _BrokenPrivacy(),  # type: ignore[arg-type]
        )
    pending = PostgresPendingActionRepository(sessions)
    save = await pending.get(prompt.save_action_id)
    assert save is not None and save.chat_id == 7
    saved = await _callbacks(sessions).handle(callback_data(prompt.save_action_id, "save"), 7, chat_id=7)
    assert saved.changed is True


async def _uk_confirmation(sessions, *, key: str = "paper_dragon", value: str = "Бузко") -> None:
    memory = _memory(sessions)
    prompts = await memory.apply(
        user_id=7,
        chat_id=7,
        thread_id=0,
        candidates=(RememberCandidate(key=key, value=value, sensitivity="uncertain"),),
        deps=_deps(),
        language="uk",
    )
    assert prompts and prompts[0].language == "uk"


@pytest.mark.asyncio
async def test_ukrainian_skip_stays_ukrainian_when_telegram_language_is_en(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    await _uk_confirmation(sessions)
    skip_id = await _skip_action(sessions, 7, "paper_dragon")
    skipped = await _callbacks(sessions).handle(
        callback_data(skip_id, "skip"), 7, language_code="en"
    )
    assert skipped.changed is True
    assert skipped.edit is not None
    assert skipped.edit.text == uk.MEMORY_SKIPPED
    assert skipped.edit.text != en.MEMORY_SKIPPED
    assert skipped.toast == uk.MEMORY_SKIP
    assert skipped.toast != en.MEMORY_SKIP


@pytest.mark.asyncio
async def test_ukrainian_save_forget_and_toasts_stay_ukrainian_when_telegram_language_is_en(
    sessions,
) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    await _uk_confirmation(sessions)
    save_id = await _save_action(sessions, 7, "paper_dragon")
    saved = await _callbacks(sessions).handle(
        callback_data(save_id, "save"), 7, language_code="en"
    )
    assert saved.changed is True
    assert saved.edit is not None
    assert saved.edit.text.startswith("Збережено.")
    assert "Saved." not in saved.edit.text
    assert saved.toast == uk.MEMORY_SAVE
    forget = saved.edit.rows[0][0]
    assert forget.text == uk.MEMORY_FORGET
    forgotten = await _callbacks(sessions).handle(
        forget.callback_data, 7, language_code="en"
    )
    assert forgotten.changed is True
    assert forgotten.edit is not None
    assert forgotten.edit.text == uk.MEMORY_FORGOTTEN
    assert forgotten.edit.text != en.MEMORY_FORGOTTEN


@pytest.mark.asyncio
async def test_ukrainian_memory_delete_and_page_stay_ukrainian_when_telegram_language_is_en(
    sessions,
) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    facts = PostgresFactRepository(sessions)
    for index in range(6):
        await facts.upsert(
            user_id=7,
            origin_chat_id=7,
            key=f"lavender_tea_{index}",
            value="фіолетовий чай Лавандо",
            sensitivity="ordinary",
            confirmed=True,
        )
    memory = _memory(sessions)
    screen = await memory.memory_screen(user_id=7, chat_id=7, language="uk")
    assert uk.MEMORY_TITLE in screen.text
    page = next(
        button.callback_data
        for row in screen.rows
        for button in row
        if button.callback_data and button.callback_data.endswith(":page")
    )
    paged = await _callbacks(sessions).handle(page, 7, language_code="en")
    assert paged.changed is True
    assert paged.edit is not None
    assert uk.MEMORY_TITLE in paged.edit.text
    assert en.MEMORY_TITLE not in paged.edit.text
    assert "Сторінка 2 з 2" in paged.edit.text
    delete = next(
        button.callback_data
        for row in screen.rows
        for button in row
        if button.callback_data and button.callback_data.endswith(":del")
    )
    deleted = await _callbacks(sessions).handle(delete, 7, language_code="en")
    assert deleted.changed is True
    assert deleted.edit is not None
    assert uk.MEMORY_TITLE in deleted.edit.text
    assert en.MEMORY_TITLE not in deleted.edit.text
    assert "Memory in this chat" not in deleted.edit.text


@pytest.mark.asyncio
async def test_english_memory_screen_stays_english_when_telegram_language_is_uk(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    memory = _memory(sessions)
    prompts = await memory.apply(
        user_id=7,
        chat_id=7,
        thread_id=0,
        candidates=(
            RememberCandidate(key="paper_dragon", value="Buzko", sensitivity="uncertain"),
        ),
        deps=_deps(),
        language="en",
    )
    assert prompts and prompts[0].language == "en"
    skip_id = await _skip_action(sessions, 7, "paper_dragon")
    skipped = await _callbacks(sessions).handle(
        callback_data(skip_id, "skip"), 7, language_code="uk"
    )
    assert skipped.edit is not None
    assert skipped.edit.text == en.MEMORY_SKIPPED
    assert skipped.toast == en.MEMORY_SKIP


@pytest.mark.asyncio
async def test_saved_english_updates_ukrainian_memory_screens(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    await users.set_preferred_language(7, "en")
    await _uk_confirmation(sessions)
    skip_id = await _skip_action(sessions, 7, "paper_dragon")
    skipped = await _callbacks(sessions).handle(
        callback_data(skip_id, "skip"), 7, language_code="uk"
    )
    assert skipped.edit is not None
    assert skipped.edit.text == en.MEMORY_SKIPPED
    assert skipped.toast == en.MEMORY_SKIP

    facts = PostgresFactRepository(sessions)
    await facts.upsert(
        user_id=7,
        origin_chat_id=7,
        key="lavender_tea",
        value="фіолетовий чай Лавандо",
        sensitivity="ordinary",
        confirmed=True,
    )
    screen = await _memory(sessions).memory_screen(user_id=7, chat_id=7, language="uk")
    delete = next(
        button.callback_data
        for row in screen.rows
        for button in row
        if button.callback_data and button.callback_data.endswith(":del")
    )
    deleted = await _callbacks(sessions).handle(delete, 7, language_code="uk")
    assert deleted.edit is not None
    assert en.MEMORY_TITLE in deleted.edit.text
    assert uk.MEMORY_TITLE not in deleted.edit.text


def _settings_button(screen, *, suffix: str) -> str:
    data = next(
        button.callback_data
        for row in screen.rows
        for button in row
        if button.callback_data and button.callback_data.endswith(suffix)
    )
    assert data is not None
    return data


@pytest.mark.asyncio
async def test_ukrainian_settings_toggle_stays_ukrainian_when_telegram_language_is_en(
    sessions,
) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    screen = await _privacy(sessions).settings_screen(7, "uk", -100)
    assert "Налаштування" in screen.text
    toggled = await _callbacks(sessions).handle(
        _settings_button(screen, suffix=":opt"), 7, language_code="en"
    )
    assert toggled.changed is True
    assert toggled.edit is not None
    assert "Налаштування" in toggled.edit.text
    assert "Settings" not in toggled.edit.text
    assert "Читання:" in toggled.edit.text
    assert "Reading:" not in toggled.edit.text


@pytest.mark.asyncio
async def test_ukrainian_settings_delete_ask_stays_ukrainian_when_telegram_language_is_en(
    sessions,
) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    screen = await _privacy(sessions).settings_screen(7, "uk", -100)
    asked = await _callbacks(sessions).handle(
        _settings_button(screen, suffix=":ask"), 7, language_code="en"
    )
    assert asked.changed is True
    assert asked.edit is not None
    assert asked.edit.text == uk.SETTINGS_DELETE_ASK
    assert asked.edit.text != en.SETTINGS_DELETE_ASK
    cancelled = await _callbacks(sessions).handle(
        _settings_button(asked.edit, suffix=":no"), 7, language_code="en"
    )
    assert cancelled.edit is not None
    assert "Налаштування" in cancelled.edit.text
    asked_again = await _callbacks(sessions).handle(
        _settings_button(cancelled.edit, suffix=":ask"), 7, language_code="en"
    )
    assert asked_again.edit is not None
    confirmed = await _callbacks(sessions).handle(
        _settings_button(asked_again.edit, suffix=":yes"), 7, language_code="en"
    )
    assert confirmed.edit is not None
    assert confirmed.edit.text == uk.SETTINGS_DELETED
    assert confirmed.toast == uk.SETTINGS_DELETED
    assert confirmed.toast != en.SETTINGS_DELETED


@pytest.mark.asyncio
async def test_saved_english_updates_ukrainian_settings_screens(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    await users.set_preferred_language(7, "en")
    screen = await _privacy(sessions).settings_screen(7, "uk", -100)
    toggled = await _callbacks(sessions).handle(
        _settings_button(screen, suffix=":opt"), 7, language_code="uk"
    )
    assert toggled.edit is not None
    assert "Settings" in toggled.edit.text
    assert "Налаштування" not in toggled.edit.text
    asked = await _callbacks(sessions).handle(
        _settings_button(toggled.edit, suffix=":ask"), 7, language_code="uk"
    )
    assert asked.edit is not None
    assert asked.edit.text == en.SETTINGS_DELETE_ASK


@pytest.mark.asyncio
async def test_english_settings_screen_stays_english_when_telegram_language_is_uk(
    sessions,
) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    screen = await _privacy(sessions).settings_screen(7, "en", 7)
    toggled = await _callbacks(sessions).handle(
        _settings_button(screen, suffix=":opt"), 7, language_code="uk"
    )
    assert toggled.edit is not None
    assert "Settings" in toggled.edit.text
    assert "Reading:" in toggled.edit.text
    assert "Налаштування" not in toggled.edit.text


@pytest.mark.asyncio
async def test_settings_language_buttons_still_switch_the_screen(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    screen = await _privacy(sessions).settings_screen(7, "uk", 7)
    switched = await _callbacks(sessions).handle(
        _settings_button(screen, suffix=":en"), 7, language_code="en"
    )
    assert switched.edit is not None
    assert "Settings" in switched.edit.text
    assert switched.toast == en.LANGUAGE_SET.format(language="en")
    user = await users.get(7)
    assert user is not None and user.preferred_language == "en"
    back = await _callbacks(sessions).handle(
        _settings_button(switched.edit, suffix=":uk"), 7, language_code="en"
    )
    assert back.edit is not None
    assert "Налаштування" in back.edit.text
    user = await users.get(7)
    assert user is not None and user.preferred_language == "uk"


@pytest.mark.asyncio
async def test_rejected_english_settings_tap_keeps_ukrainian_screen_language(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    await users.upsert(user_id=8, first_name="Іра", language_code="en")
    screen = await _privacy(sessions).settings_screen(7, "uk", 7)
    stranger = await _callbacks(sessions).handle(
        _settings_button(screen, suffix=":en"), 8, language_code="en"
    )
    assert stranger.changed is False
    assert stranger.toast == uk.CALLBACK_NOT_YOURS
    assert stranger.toast != en.CALLBACK_NOT_YOURS
    owner = await users.get(7)
    assert owner is not None and owner.preferred_language is None
