from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from tests.yuko.fakes import FakeIntent, FakeReply, ordinary_fact
from tests.yuko.helpers import build_turns, turn
from yuko.domain.turn import Mention, ReplyDraft
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.turn import looks_like_repeat_nudge, replies_are_near_duplicates


@pytest.mark.asyncio
async def test_privacy_exit_does_not_log_or_call_the_model(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, username="olya", first_name="Оля", language_code="uk")
    await users.set_opt_out(7, True)
    turns, reply, intent, vibe = await build_turns(sessions)
    result = await turns.handle(turn())
    assert result.kind == "silence"
    assert "check_privacy" in result.steps
    assert "log_chat" not in result.steps
    assert reply.calls == 0
    assert intent.calls == 0
    assert vibe.calls == 0
    stored = await PostgresMessageRepository(sessions).recent_in_thread(-100, 0)
    assert stored == []


@pytest.mark.asyncio
async def test_moderation_exit_nudges_and_skips_the_model(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, vibe = await build_turns(sessions)
    # Hard abuse still auto-nudges; mild "тупий" alone must not (see café moderation tests).
    result = await turns.handle(turn(text="ти мудак"))
    assert result.kind == "nudge"
    assert result.messages
    assert "Оля" in result.messages[0].text
    assert result.sticker_mood in {"warn-light", "shy", "clown"}
    assert result.messages[0].sticker_file_id
    assert reply.calls == 0
    assert vibe.calls == 0
    assert "log_chat" not in result.steps
    second = await turns.handle(turn(text="ти мудак", telegram_message_id=11))
    assert second.kind != "nudge"


@pytest.mark.asyncio
async def test_gate_silence_still_logs_the_line(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(turn(text="просто балакаємо про погоду"))
    assert result.kind == "silence"
    assert "gate" in result.steps
    assert reply.calls == 0
    stored = await PostgresMessageRepository(sessions).recent_in_thread(-100, 0)
    assert [row.content for row in stored] == ["просто балакаємо про погоду"]


@pytest.mark.asyncio
async def test_mention_of_another_person_does_not_reply(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(turn(text="привіт @olya", mentions=(Mention(username="olya"),)))
    assert result.kind == "silence"
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_reply_persists_exchange_and_chat_scoped_fact(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    draft = ReplyDraft(text="Матча звучить добре.", remember=(ordinary_fact(),), language="uk")
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=FakeReply(draft))
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="я люблю матчу"))
    assert result.kind == "reply"
    assert result.messages[0].text == "Матча звучить добре."
    assert reply.calls == 1
    rows = await PostgresMessageRepository(sessions).recent_for_user(7, 7)
    roles = {row.role for row in rows}
    assert roles == {"user", "assistant"}
    assert sum(1 for row in rows if row.role == "user") == 1
    facts = await PostgresFactRepository(sessions).list_for_chat(7, 7)
    assert [(fact.key, fact.value, fact.origin_chat_id) for fact in facts] == [("usual_drink", "матча", 7)]
    assert await PostgresFactRepository(sessions).list_for_chat(7, -100) == []


@pytest.mark.asyncio
async def test_recall_stays_inside_the_chat(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    messages = PostgresMessageRepository(sessions)
    await messages.add(chat_id=-200, thread_id=0, user_id=7, role="user", content="секрет іншого чату")
    facts = PostgresFactRepository(sessions)
    await facts.upsert(
        user_id=7,
        origin_chat_id=-200,
        key="usual_drink",
        value="какао",
        sensitivity="ordinary",
        confirmed=True,
    )
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=FakeReply(ReplyDraft(text="ок")))
    await turns.handle(turn(text="Юко, що я п'ю?"))
    assert "секрет іншого чату" not in reply.last_user_text
    assert "какао" not in reply.last_user_text


@pytest.mark.asyncio
async def test_model_failure_returns_fallback(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, _reply, _intent, _vibe = await build_turns(
        sessions, reply=FakeReply(error=RuntimeError("model down"))
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="привіт"))
    assert result.kind == "fallback"
    assert result.messages[0].text


@pytest.mark.asyncio
async def test_pending_prompt_stops_the_turn(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    pending = PostgresPendingActionRepository(sessions)
    await pending.add(
        kind="watch_candidate",
        chat_id=7,
        owner_user_id=7,
        thread_id=0,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        payload={"key": "usual_drink"},
        prompt_message_id=44,
    )
    turns, reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="так", reply_to_message_id=44)
    )
    assert result.kind == "pending"
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_watch_intent_leaves_the_chat_reply_path(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(
        sessions, intent=FakeIntent(intent="watch_create", query="Frieren")
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="стеж за новинами Frieren щотижня"))
    assert result.kind == "reply"
    assert reply.calls == 0
    assert "present" not in result.steps


def test_repeat_nudge_and_near_duplicate_helpers() -> None:
    assert looks_like_repeat_nudge("Так подивися")
    assert looks_like_repeat_nudge("Юко так подивися")
    assert looks_like_repeat_nudge("look again")
    assert not looks_like_repeat_nudge("Юко яке аніме я просив?")
    assert replies_are_near_duplicates(
        "Ти просив ARIA The ANIMATION — легке й затишне.",
        "Ти просив ARIA The ANIMATION — легке і затишне!",
    )
    assert not replies_are_near_duplicates("Матча?", "ARIA The ANIMATION")


@pytest.mark.asyncio
async def test_followup_nudge_does_not_resend_same_anime_answer(sessions) -> None:
    """Live TEST: «яке аніме я просив» then «так подивися» must not duplicate ARIA."""
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Олександр")
    aria = "Ти просив ARIA The ANIMATION — легке кафешне аніме."
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        reply=FakeReply(ReplyDraft(text=aria, language="uk")),
    )
    first = await turns.handle(
        turn(chat_type="private", chat_id=7, user_id=7, text="Юко яке аніме я просив?")
    )
    assert first.kind == "reply"
    assert first.messages[0].text == aria
    second = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            user_id=7,
            text="Так подивися",
            telegram_message_id=11,
        )
    )
    assert second.kind == "reply"
    assert second.messages[0].text != aria
    assert "dedupe_reply" in second.steps
    assert "щойно" in second.messages[0].text.lower()


@pytest.mark.asyncio
async def test_sensitive_fact_waits_for_confirmation(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    draft = ReplyDraft(
        text="Запам'ятаю, якщо скажеш.",
        remember=(ordinary_fact("health_note", "алергія"),),
        language="uk",
    )
    draft = ReplyDraft(
        text="Запам'ятаю, якщо скажеш.",
        remember=(
            __import__("yuko.domain.turn", fromlist=["RememberCandidate"]).RememberCandidate(
                key="health_note", value="алергія", sensitivity="sensitive"
            ),
        ),
        language="uk",
    )
    turns, _reply, _intent, _vibe = await build_turns(sessions, reply=FakeReply(draft))
    await turns.handle(turn(chat_type="private", chat_id=7, text="у мене алергія"))
    visible = await PostgresFactRepository(sessions).list_for_chat(7, 7)
    assert visible == []
    stored = await PostgresFactRepository(sessions).get(7, 7, "health_note")
    assert stored is not None and stored.confirmed is False
