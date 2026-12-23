from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from pydantic_ai.models.function import FunctionModel

from tests.yuko.fakes import FakeIntent, FakeReply, ordinary_fact
from tests.yuko.helpers import build_turns, turn
from yuko.agents.reply import PydanticReplyAgent
from yuko.domain.replied import RepliedBotMessage
from yuko.domain.turn import Mention, ReplyDraft
from yuko.i18n import uk
from yuko.integrations.models import ModelClient
from yuko.settings import ConfigLoader
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.turn import (
    looks_like_look_again,
    looks_like_repeat_nudge,
    replies_are_near_duplicates,
    should_send_poster,
)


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
@pytest.mark.parametrize(
    "chat",
    [
        dict(chat_id=-100, chat_type="supergroup"),
        dict(chat_id=7, chat_type="private"),
    ],
)
async def test_reply_to_a_bot_message_injects_the_stored_snippet_once(sessions, chat: dict) -> None:
    """#142: a reply to Yuko puts the stored snippet into the prompt once."""
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    snippet = "попередня відповідь про какао"
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=FakeReply(ReplyDraft(text="далі про какао")))
    await turns.record_sent_reply(
        chat_id=chat["chat_id"], message_id=55, user_id=7, snippet=snippet
    )
    result = await turns.handle(
        turn(
            **chat,
            text="а далі?",
            telegram_message_id=56,
            reply_to_message_id=55,
            reply_to_user_id=99,
            reply_text=snippet,
        )
    )
    assert result.kind == "reply"
    cue = RepliedBotMessage(snippet=snippet).cue()
    assert reply.calls == 1
    assert reply.last_user_text.count(cue) == 1
    assert snippet in reply.last_user_text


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
async def test_hung_reply_model_hits_deadline_and_returns_fallback(
    sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def hang(_messages, _info):
        await asyncio.sleep(3600)

    monkeypatch.setenv("MODEL_TIMEOUT_SECONDS", "0.05")
    monkeypatch.setenv("AGENT_DEADLINE_SECONDS", "0.1")
    models = ModelClient(ConfigLoader.from_environment(_env_file=None))
    monkeypatch.setattr(models, "model_for", lambda role, model_name=None: FunctionModel(hang))
    turns, _reply, _intent, _vibe = await build_turns(sessions, reply=PydanticReplyAgent(models))
    async with asyncio.timeout(5):
        result = await turns.handle(turn(chat_type="private", chat_id=7, text="привіт"))
    assert result.kind == "fallback"
    assert result.messages[0].text == uk.FALLBACK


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
    assert looks_like_look_again("так подивися")
    assert looks_like_repeat_nudge("Юко так подивися")
    assert looks_like_repeat_nudge("look again")
    assert not looks_like_repeat_nudge("Юко яке аніме я просив?")
    assert not looks_like_look_again("так")
    assert replies_are_near_duplicates(
        "Ти просив ARIA The ANIMATION — легке й затишне.",
        "Ти просив ARIA The ANIMATION — легке і затишне!",
    )
    assert not replies_are_near_duplicates("Матча?", "ARIA The ANIMATION")
    # Live Café paraphrases sit well below the 0.82 collapse threshold.
    assert not replies_are_near_duplicates(
        "Ти просив ARIA The ANIMATION — своє улюблене аніме для батареї MB47 ☕",
        "Ось, дивись — ARIA The ANIMATION, затишна прогулянка каналами Нео-Венеції ☕",
    )
    assert should_send_poster("так подивися", None, "ARIA The ANIMATION") is False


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
async def test_cafe_look_again_paraphrase_acks_without_poster(sessions) -> None:
    """Live Café path: reply «так подивися» after ARIA must not send a second full answer."""
    users = PostgresUserRepository(sessions)
    await users.upsert(
        user_id=277742269,
        first_name="Oleksandr",
        language_code="en",
    )
    first_text = "Ти просив ARIA The ANIMATION — своє улюблене аніме для батареї MB47 ☕"
    paraphrase = "Ось, дивись — ARIA The ANIMATION, затишна прогулянка каналами Нео-Венеції ☕"
    reply = FakeReply(ReplyDraft(text=first_text, language="uk"))
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_search", query="ARIA The ANIMATION"),
        reply=reply,
    )
    cafe = dict(
        chat_id=-5530821534,
        chat_type="supergroup",
        user_id=277742269,
        language_code="en",
        display_name="Oleksandr",
        bot_id=99,
        bot_username="melvoice_bot",
    )
    first = await turns.handle(
        turn(
            **cafe,
            text="Юко яке аніме я просив?",
            telegram_message_id=101,
        )
    )
    assert first.kind == "reply"
    assert first.messages[0].text == first_text
    await turns.record_sent_reply(
        chat_id=-5530821534,
        message_id=202,
        user_id=277742269,
        snippet=first.messages[0].text,
    )
    reply.draft = ReplyDraft(
        text=paraphrase,
        anime_image="ARIA The ANIMATION",
        language="uk",
    )
    second = await turns.handle(
        turn(
            **cafe,
            text="так подивися",
            telegram_message_id=103,
            reply_to_message_id=202,
            reply_to_user_id=99,
            reply_text=first.messages[0].text,
        )
    )
    assert second.kind == "reply"
    assert second.messages[0].text == "Так, як уже казала щойно."
    assert "ARIA" not in second.messages[0].text
    assert second.poster_title is None
    assert second.poster_url is None
    assert "dedupe_reply" in second.steps
    stored = await PostgresMessageRepository(sessions).recent_in_thread(-5530821534, 0)
    assistant = [row.content for row in stored if row.role == "assistant"]
    assert assistant[0] == "Так, як уже казала щойно."


@pytest.mark.asyncio
async def test_new_anime_ask_after_aria_is_not_collapsed(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    reply = FakeReply(ReplyDraft(text="Ти просив ARIA The ANIMATION.", language="uk"))
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=reply)
    await turns.handle(turn(text="Юко яке аніме я просив?"))
    reply.draft = ReplyDraft(text="Ось постер Mushishi.", anime_image="Mushishi", language="uk")
    second = await turns.handle(
        turn(text="Юко покажи постер Mushishi", telegram_message_id=12)
    )
    assert second.kind == "reply"
    assert second.messages[0].text == "Ось постер Mushishi."
    assert "dedupe_reply" not in second.steps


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
