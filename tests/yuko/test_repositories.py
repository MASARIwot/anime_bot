from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from yuko.domain.chat import Chat
from yuko.domain.memory import Fact, Message
from yuko.domain.user import User
from yuko.repositories.chats import PostgresChatRepository
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.ops import PostgresOpsRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.prompt_rules import PostgresPromptRuleRepository
from yuko.domain.docs import TelegraphDocsPage
from yuko.repositories.summaries import PostgresSummaryRepository
from yuko.repositories.telegraph_docs import PostgresTelegraphDocsRepository
from yuko.repositories.unit_of_work import UnitOfWork
from yuko.repositories.users import PostgresUserRepository
from yuko.repositories.watch_tasks import PostgresWatchTaskRepository
from yuko.repositories.work_items import PostgresWorkItemRepository


@pytest.mark.asyncio
async def test_users_and_chats_return_domain_objects(sessions) -> None:
    users = PostgresUserRepository(sessions)
    chats = PostgresChatRepository(sessions)

    user = await users.upsert(user_id=42, username="yuko_fan", first_name="Оля", language_code="uk")
    assert isinstance(user, User)
    assert user.opted_out is False
    updated = await users.upsert(user_id=42, username="olya", first_name="Оля", language_code="uk")
    assert updated.username == "olya"
    opted = await users.set_opt_out(42, True)
    assert opted is not None and opted.opted_out is True
    lang = await users.set_preferred_language(42, "uk")
    assert lang is not None and lang.preferred_language == "uk"
    again = await users.upsert(user_id=42, username="olya", first_name="Оля", language_code="en")
    assert again.opted_out is True
    assert again.preferred_language == "uk"

    chat = await chats.upsert(chat_id=-100, chat_type="group", title="Кафе", is_forum=True)
    assert isinstance(chat, Chat)
    assert chat.title == "Кафе"
    member = await chats.touch_member(-100, 42)
    assert member.user_id == 42
    left = await chats.set_membership(-100, status="left", bot_is_admin=False)
    assert left is not None and left.status == "left"
    assert await chats.get(-100) is not None
    assert await chats.get_member(-100, 42) is not None


@pytest.mark.asyncio
async def test_messages_are_scoped_to_chat_and_user(sessions) -> None:
    messages = PostgresMessageRepository(sessions)
    first = await messages.add(
        chat_id=1, thread_id=0, user_id=7, role="user", content="привіт", telegram_message_id=10
    )
    assert isinstance(first, Message)
    await messages.add(chat_id=2, thread_id=0, user_id=7, role="user", content="інший чат")
    await messages.add(chat_id=1, thread_id=5, user_id=7, role="assistant", content="тема")
    await messages.add(
        chat_id=1,
        thread_id=0,
        user_id=7,
        role="user",
        content="з вектором",
        embedding=[0.1, 0.2, 0.3],
    )

    thread = await messages.recent_in_thread(1, 0, limit=30)
    assert {item.content for item in thread} == {"привіт", "з вектором"}
    assert all(item.chat_id == 1 for item in thread)

    user_rows = await messages.recent_for_user(1, 7, limit=20)
    assert {item.content for item in user_rows} == {"привіт", "тема", "з вектором"}

    embedded = await messages.recent_embedded(1, 7)
    assert len(embedded) == 1
    assert embedded[0].embedding == pytest.approx([0.1, 0.2, 0.3])

    stored = await messages.set_embedding(first.id, [1.0, 0.0])
    assert stored is not None and stored.embedding == pytest.approx([1.0, 0.0])

    snippet = await messages.add_bot_message(chat_id=1, message_id=99, user_id=7, snippet="відповідь")
    loaded = await messages.get_bot_message(1, 99)
    assert loaded is not None and loaded.snippet == snippet.snippet
    assert await messages.get_bot_message(2, 99) is None


@pytest.mark.asyncio
async def test_facts_are_unique_per_user_and_chat(sessions) -> None:
    facts = PostgresFactRepository(sessions)
    saved = await facts.upsert(
        user_id=7,
        origin_chat_id=1,
        key="usual_drink",
        value="матча",
        sensitivity="ordinary",
        confirmed=True,
    )
    assert isinstance(saved, Fact)
    replaced = await facts.upsert(
        user_id=7,
        origin_chat_id=1,
        key="usual_drink",
        value="раф",
        sensitivity="ordinary",
        confirmed=True,
    )
    assert replaced.value == "раф"
    assert replaced.id == saved.id

    other_chat = await facts.upsert(
        user_id=7,
        origin_chat_id=2,
        key="usual_drink",
        value="какао",
        sensitivity="ordinary",
        confirmed=True,
    )
    assert other_chat.id != saved.id

    await facts.upsert(
        user_id=7,
        origin_chat_id=1,
        key="secret",
        value="приховано",
        sensitivity="sensitive",
        confirmed=False,
    )
    visible = await facts.list_for_chat(7, 1)
    assert [item.key for item in visible] == ["usual_drink"]
    assert await facts.get(7, 1, "usual_drink") is not None
    assert [item.origin_chat_id for item in await facts.list_for_chat(7, 2)] == [2]
    assert len(await facts.list_for_user(7)) == 3
    assert await facts.delete(replaced.id, 7) is True
    assert await facts.delete_for_user(7) == 2


@pytest.mark.asyncio
async def test_summaries_pending_watch_and_menu(sessions) -> None:
    summaries = PostgresSummaryRepository(sessions)
    pending = PostgresPendingActionRepository(sessions)
    watches = PostgresWatchTaskRepository(sessions)
    menu = PostgresMenuRepository(sessions)

    summary = await summaries.add(
        chat_id=1, thread_id=0, kind="chat", summary="розмова про аніме", embedding=[0.5]
    )
    await summaries.add(chat_id=1, thread_id=0, kind="user", summary="епізод", user_id=7)
    assert (await summaries.list_for_chat(1, 0))[0].summary in {"розмова про аніме", "епізод"}
    assert len(await summaries.list_for_user(1, 7)) == 1
    assert summary.embedding == pytest.approx([0.5])

    expires = datetime.now(timezone.utc) + timedelta(hours=1)
    action = await pending.add(
        kind="confirm_fact",
        chat_id=1,
        owner_user_id=7,
        expires_at=expires,
        payload={"key": "usual_drink"},
        prompt_message_id=55,
        action_id="tok_abc",
    )
    assert action.payload["key"] == "usual_drink"
    found = await pending.find_open_prompt(1, 7, 55)
    assert found is not None and found.id == "tok_abc"
    consumed = await pending.consume("tok_abc")
    assert consumed is not None and consumed.consumed_at is not None
    assert await pending.consume("tok_abc") is None
    assert await pending.get("tok_abc") is not None

    due = datetime.now(timezone.utc) - timedelta(minutes=1)
    task = await watches.create(
        owner_user_id=7,
        chat_id=7,
        origin_chat_id=1,
        origin="group",
        visibility="private",
        raw_request="стеж за новинами",
        status="active",
        cadence="weekly",
        next_run_at=due,
        subject="Frieren",
        subject_kind="anime",
    )
    claimed = await watches.claim_due()
    assert [item.id for item in claimed] == [task.id]
    assert claimed[0].locked_until is not None
    assert await watches.claim_due() == []
    run = await watches.add_run(task_id=task.id, status="ok", result_summary="без змін", result_hash="abc")
    assert run.task_id == task.id
    assert len(await watches.list_runs(task.id)) == 1
    listed = await watches.list_for_owner(7)
    assert listed[0].id == task.id

    item = await menu.upsert(section="coffee", name="Espresso", price="50", description="shot")
    await menu.upsert(section="tea", name="Espresso", price="40", description="tea shot")
    updated = await menu.update_price("coffee", "Espresso", "55")
    assert updated is not None and updated.price == "55"
    tea = await menu.get("tea", "Espresso")
    assert tea is not None and tea.price == "40"
    assert item.section == "coffee"
    assert await menu.delete("tea", "Espresso") is True
    assert len(await menu.list_all()) == 1


@pytest.mark.asyncio
async def test_moderation_ops_and_prompt_rules(sessions, engine) -> None:
    moderation = PostgresModerationRepository(sessions)
    ops = PostgresOpsRepository(sessions)
    rules = PostgresPromptRuleRepository(sessions)

    seeded = await moderation.seed_defaults_if_empty()
    assert seeded > 0
    assert await moderation.seed_defaults_if_empty() == 0
    added = await moderation.add_keyword("НовеСлово", added_by=1)
    assert added.keyword == "новеслово"
    keywords = await moderation.list_keywords()
    assert any(item.keyword == "новеслово" for item in keywords)

    report = await moderation.create_report(
        chat_id=1,
        reporter_user_id=2,
        reported_user_id=3,
        reason="спам",
        reported_excerpt="текст",
        analysis={"verdict": "warn"},
    )
    assert report.analysis == {"verdict": "warn"}
    closed = await moderation.set_report_status(report.id, "warned", resolved_by=9)
    assert closed is not None and closed.status == "warned"
    warn = await moderation.add_warn(chat_id=1, user_id=3, username="bob", reason="спам", report_id=report.id)
    assert warn.chat_id == 1
    assert await moderation.count_warns(1, 3) == 1
    assert await moderation.count_warns(2, 3) == 0
    action = await moderation.add_action(report_id=report.id, action="warn", actor_user_id=9, detail="спам")
    assert action.action == "warn"

    feedback = await ops.add_feedback(user_id=2, chat_id=1, body="більше матчі")
    assert feedback.body == "більше матчі"
    event = await ops.add_event(kind="joined", chat_id=1, detail="added")
    assert event.kind == "joined"
    assert await ops.has_recent_event("joined", 1) is True
    assert await ops.has_recent_event("left", 1) is False
    media = await ops.put_media("poster:1", "file-1")
    assert (await ops.get_media("poster:1")) is not None
    assert media.file_id == "file-1"

    async with engine.begin() as connection:
        await connection.execute(
            text(
                "INSERT INTO prompt_rules (body, active, source, created_at) VALUES "
                "('будь коротшою', true, 'manual', now()),"
                "('чернетка', false, 'manual', now())"
            )
        )
    active = await rules.list_active()
    assert [item.body for item in active] == ["будь коротшою"]


@pytest.mark.asyncio
async def test_chat_id_rewrite_moves_history(sessions) -> None:
    chats = PostgresChatRepository(sessions)
    messages = PostgresMessageRepository(sessions)
    facts = PostgresFactRepository(sessions)
    await chats.upsert(chat_id=-50, chat_type="group", title="Стара")
    await chats.touch_member(-50, 7)
    await messages.add(chat_id=-50, thread_id=0, user_id=7, role="user", content="до міграції")
    await facts.upsert(
        user_id=7,
        origin_chat_id=-50,
        key="usual_drink",
        value="матча",
        sensitivity="ordinary",
        confirmed=True,
    )
    work_items = PostgresWorkItemRepository(sessions)
    item = await work_items.create(
        chat_id=-50,
        thread_id=0,
        created_by=7,
        visibility="chat",
        title="переїзд",
        assignee_user_id=7,
    )

    await chats.rewrite_chat_id(-50, -10050)
    moved = await chats.get(-10050)
    assert moved is not None
    assert moved.chat_type == "supergroup"
    assert await chats.get(-50) is None
    assert (await messages.recent_in_thread(-10050, 0))[0].content == "до міграції"
    assert await facts.get(7, -10050, "usual_drink") is not None
    assert await chats.get_member(-10050, 7) is not None
    moved_item = await work_items.get(item.id)
    assert moved_item is not None
    assert moved_item.chat_id == -10050

    await chats.rewrite_chat_id(-50, -10050)
    assert (await chats.get(-10050)).chat_type == "supergroup"


@pytest.mark.asyncio
async def test_unit_of_work_rolls_back(sessions) -> None:
    async with UnitOfWork(sessions) as uow:
        await uow.users.upsert(user_id=77, username="tmp")
        await uow.rollback()
    users = PostgresUserRepository(sessions)
    assert await users.get(77) is None

    async with UnitOfWork(sessions) as uow:
        await uow.users.upsert(user_id=78, username="kept")
    assert await users.get(78) is not None


@pytest.mark.asyncio
async def test_telegraph_docs_store_keeps_account_and_pages(sessions) -> None:
    store = PostgresTelegraphDocsRepository(sessions)
    assert await store.get_access_token() is None
    await store.save_access_token("tok-one")
    await store.save_page(
        TelegraphDocsPage(
            doc_id="architecture",
            language="en",
            page_index=0,
            path="Arch-1",
            url="https://telegra.ph/Arch-1",
        )
    )
    await store.save_page(
        TelegraphDocsPage(
            doc_id="architecture",
            language="en",
            page_index=1,
            path="Arch-2",
            url="https://telegra.ph/Arch-2",
        )
    )
    await store.save_access_token("tok-two")
    pages = await store.list_pages()
    assert await store.get_access_token() == "tok-two"
    assert [(page.page_index, page.path) for page in pages] == [(0, "Arch-1"), (1, "Arch-2")]
    await store.delete_page(doc_id="architecture", language="en", page_index=1)
    remaining = await store.list_pages()
    assert [(page.page_index, page.path) for page in remaining] == [(0, "Arch-1")]
