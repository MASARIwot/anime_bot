"""Group replies may omit a trailing emoji; consecutive closers must not lock."""

from __future__ import annotations

import pytest

from tests.yuko.fakes import FakeReply
from tests.yuko.helpers import build_turns, turn
from yuko.domain.reply_style import omit_repeated_trailing_emoji, trailing_emoji
from yuko.domain.turn import ReplyDraft
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.prompt_rules import PostgresPromptRuleRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.persona import PersonaBuilder
from yuko.services.stickers import StickerCatalog


LIVE_FIRST = "Хто саме «у них» — нордіки? 😄"
LIVE_SECOND = "і наливаємо генмайчу, бо паніка без чаю — це вже поганий фінал арки 😄"


def test_trailing_emoji_reads_a_closer_and_allows_none() -> None:
    assert trailing_emoji(LIVE_SECOND) == "😄"
    assert trailing_emoji("Хто саме «у них» — нордіки?") is None
    assert trailing_emoji("кава готова ☕") == "☕"
    assert trailing_emoji("") is None


def test_repeated_trailing_emoji_is_not_required() -> None:
    kept = omit_repeated_trailing_emoji(LIVE_FIRST, None)
    assert kept == LIVE_FIRST
    stripped = omit_repeated_trailing_emoji(LIVE_SECOND, LIVE_FIRST)
    assert stripped == "і наливаємо генмайчу, бо паніка без чаю — це вже поганий фінал арки"
    assert trailing_emoji(stripped) is None
    bare = omit_repeated_trailing_emoji("Нордіки з Вінланду.", LIVE_FIRST)
    assert bare == "Нордіки з Вінланду."
    varied = omit_repeated_trailing_emoji("Тоді матча, не паніка ☕", LIVE_FIRST)
    assert varied.endswith("☕")
    assert trailing_emoji(varied) == "☕"


@pytest.mark.asyncio
async def test_group_persona_does_not_force_a_trailing_smiley(sessions) -> None:
    builder = PersonaBuilder(
        PostgresPromptRuleRepository(sessions),
        PostgresMenuRepository(sessions),
        StickerCatalog.load(),
    )
    group = await builder.build(
        chat_type="supergroup",
        language="uk",
        vibe=None,
        context="(none)",
        previous_reply=LIVE_FIRST,
    )
    lowered = group.lower()
    assert "pg-17" in lowered
    assert "optional" in lowered
    assert "never force a smiley" in lowered
    assert "no emoji at all" in lowered
    assert "😄" in group
    assert "do not end this reply with that same emoji" in lowered
    dm = await builder.build(
        chat_type="private",
        language="uk",
        vibe=None,
        context="(none)",
        previous_reply=LIVE_FIRST,
    )
    assert "never force a smiley" not in dm.lower()


@pytest.mark.asyncio
async def test_consecutive_group_replies_can_omit_a_repeated_smiley(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    reply = FakeReply(ReplyDraft(text=LIVE_FIRST, language="uk"))
    turns, fake, _intent, _vibe = await build_turns(sessions, reply=reply)
    first = await turns.handle(turn(text="Юко, хто такі нордіки?"))
    assert first.kind == "reply"
    assert first.messages[0].text == LIVE_FIRST
    fake.draft = ReplyDraft(text=LIVE_SECOND, language="uk")
    second = await turns.handle(
        turn(text="Юко, а що з чаєм?", telegram_message_id=11)
    )
    assert "😄" in fake.last_system
    assert "do not end this reply with that same emoji" in fake.last_system.lower()
    assert second.kind == "reply"
    assert second.messages[0].text == (
        "і наливаємо генмайчу, бо паніка без чаю — це вже поганий фінал арки"
    )
    assert not second.messages[0].text.endswith("😄")
    assert "emoji_style" in second.steps
    stored = await PostgresMessageRepository(sessions).recent_in_thread(-100, 0)
    assistant = [row.content for row in stored if row.role == "assistant"]
    assert assistant[0] == second.messages[0].text
    assert assistant[1] == LIVE_FIRST


@pytest.mark.asyncio
async def test_consecutive_group_replies_can_vary_or_skip_emoji(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    reply = FakeReply(ReplyDraft(text="Нордіки — це північани з саг.", language="uk"))
    turns, fake, _intent, _vibe = await build_turns(sessions, reply=reply)
    first = await turns.handle(turn(text="Юко, хто такі нордіки?"))
    assert first.messages[0].text == "Нордіки — це північани з саг."
    fake.draft = ReplyDraft(text="Тоді генмайча, без паніки ☕", language="uk")
    second = await turns.handle(
        turn(text="Юко, що порадиш до розмови?", telegram_message_id=11)
    )
    assert second.messages[0].text.endswith("☕")
    fake.draft = ReplyDraft(text="Можна й без емодзі.", language="uk")
    third = await turns.handle(
        turn(text="Юко, і ще одне питання.", telegram_message_id=12)
    )
    assert third.messages[0].text == "Можна й без емодзі."
    assert trailing_emoji(third.messages[0].text) is None


@pytest.mark.asyncio
async def test_private_replies_keep_a_repeated_trailing_smiley(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    reply = FakeReply(ReplyDraft(text=LIVE_FIRST, language="uk"))
    turns, fake, _intent, _vibe = await build_turns(sessions, reply=reply)
    first = await turns.handle(
        turn(chat_type="private", chat_id=7, text="хто такі нордіки?")
    )
    assert first.messages[0].text.endswith("😄")
    fake.draft = ReplyDraft(text=LIVE_SECOND, language="uk")
    second = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="а що з чаєм?",
            telegram_message_id=11,
        )
    )
    assert second.messages[0].text.endswith("😄")
    assert "emoji_style" not in second.steps
