"""Unnamed «меню з персонажами» asks which roster; it does not leak the last lookup."""

from __future__ import annotations

import pytest

from tests.yuko.fakes import FakeIntent, FakePollClient, FakePollDrafter, FakeReply
from tests.yuko.helpers import build_turns, turn
from yuko.domain.catalog_browse import parse_catalog_browse_ask
from yuko.domain.character_menu import looks_like_unnamed_character_menu_ask
from yuko.domain.reply_length import ReplyLength, ReplyLengthPolicy
from yuko.domain.turn import ReplyDraft
from yuko.i18n import catalog
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.gate import decide
from yuko.services.polls import PollService, looks_like_button_menu_ask, looks_like_poll_ask

POLICY = ReplyLengthPolicy()

LIVE_ASKS = (
    "А ну дай меню з персонажами",
    "меню з персонажами",
)
YUKONG_LOOKUP = "Юко, хто така Юйкун?"
YUKONG_REPLY = (
    "Якщо ти про Юйкун із Honkai: Star Rail: вона 4★ персонаж Гармонії "
    "з уявною стихією та головує в Комісії з польотів Сяньчжоу Лофу."
)
LEAKED_MINI_MENU = (
    "Ось мініменю напоїв за персонажами: 🥤 - Юйкун — V60: виважено й точно, як її постріли."
)
MULTI_CHARACTER_MENU = (
    "Ось мініменю напоїв за персонажами:\n"
    "- Юйкун — V60: виважено й точно, як її постріли.\n"
    "- Фуріна — Matcha Latte: театрально й легко.\n"
    "- Кафка — Espresso Tonic: різко й солодко."
)


def test_unnamed_character_menu_is_not_cafe_catalog_or_poll() -> None:
    for phrase in LIVE_ASKS:
        assert looks_like_unnamed_character_menu_ask(phrase), phrase
        assert parse_catalog_browse_ask(phrase) is None, phrase
        assert not looks_like_poll_ask(phrase), phrase
        assert not looks_like_button_menu_ask(phrase), phrase
        assert phrase.strip() not in {"/menu", "/menu@yuko_bot", "меню", "меню кав'ярні"}
    assert parse_catalog_browse_ask("меню персонажів геншин") is not None
    assert parse_catalog_browse_ask("меню genshin") is not None
    assert parse_catalog_browse_ask("меню таро") is not None
    assert parse_catalog_browse_ask("меню примархів") is not None
    assert not looks_like_unnamed_character_menu_ask("меню персонажів геншин")
    assert not looks_like_unnamed_character_menu_ask("меню genshin")
    assert not looks_like_unnamed_character_menu_ask("меню таро")
    assert not looks_like_unnamed_character_menu_ask("меню примархів")
    assert not looks_like_unnamed_character_menu_ask("меню")
    assert not looks_like_unnamed_character_menu_ask("/menu")
    assert not looks_like_unnamed_character_menu_ask("меню кав'ярні")
    assert not looks_like_unnamed_character_menu_ask("меню з кнопочками")
    assert looks_like_button_menu_ask("меню з кнопочками")
    for phrase in (
        "menu with characters",
        "меню всіх персонажів",
        "меню для персонажів",
        "меню з усіма персонажами",
        "menu with all the characters",
        "дай меню з персонажами, якщо не важко",
        "якщо не важко, дай меню з персонажами",
        "меню з персонажами, не напої",
        "меню з персонажами, не треба напої",
        "меню з персонажами не треба напоїв",
    ):
        assert looks_like_unnamed_character_menu_ask(phrase), phrase
        assert parse_catalog_browse_ask(phrase) is None, phrase
        assert not looks_like_poll_ask(phrase), phrase
        assert not looks_like_button_menu_ask(phrase), phrase
    for phrase in (
        "не давай меню з персонажами",
        "що таке меню з персонажами?",
        "чому в меню немає персонажів?",
        "вчора говорили про меню і персонажів",
        "Юко, не треба меню з персонажами",
        "ми обговорюємо меню з персонажами",
        "no character menu",
        "not the character menu",
        "don't give me the character menu",
        "не хочу меню з персонажами",
        "не давайте меню з персонажами",
        "не треба давати меню з персонажами",
        "don't want character menu",
        "меню з персонажами не треба",
        "меню з персонажами не треба,",
        "меню з персонажами не треба, дякую",
        "меню з персонажами не треба. дякую",
        "меню з персонажами не треба — дякую",
        "меню з персонажами. не треба",
        "меню з персонажами не треба, Юко",
        "меню з персонажами не треба мені",
        "меню з персонажами не треба його",
        "character menu is not needed",
        "character menu is not needed, thanks",
        "character menu is not needed. thanks",
        "character menu is not needed thanks",
        "menu characteristics",
        "menu with all the characteristics",
    ):
        assert not looks_like_unnamed_character_menu_ask(phrase), phrase


def test_unnamed_character_menu_stays_silent_in_group_without_address() -> None:
    for phrase in LIVE_ASKS:
        decision = decide(
            turn(chat_id=-5530821534, chat_type="group", text=phrase)
        )
        assert decision.should_reply is False, phrase


def test_group_character_menu_keeps_every_listed_character() -> None:
    for phrase in (*LIVE_ASKS, "дай меню з персонажами, якщо не важко"):
        length = POLICY.classify(phrase, chat_type="supergroup")
        assert length is ReplyLength.OPEN, phrase
        fitted = POLICY.fit(MULTI_CHARACTER_MENU, ask=phrase, length=length)
        assert fitted == MULTI_CHARACTER_MENU
        assert "Юйкун" in fitted
        assert "Фуріна" in fitted
        assert "Кафка" in fitted
        clipped = POLICY.fit(
            MULTI_CHARACTER_MENU, ask=phrase, length=ReplyLength.BRIEF
        )
        # BRIEF keeps the header plus the first character and drops the rest.
        assert "Юйкун" in clipped
        assert "Фуріна" not in clipped
        assert "Кафка" not in clipped


async def _lookup_then_menu(
    sessions,
    *,
    menu_ask: str,
    chat_type: str,
    chat_id: int,
    lookup_text: str,
) -> tuple[str, FakeReply]:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    reply = FakeReply(ReplyDraft(text=YUKONG_REPLY, language="uk"))
    turns, reply_agent, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=reply,
    )
    lookup = await turns.handle(
        turn(
            chat_id=chat_id,
            chat_type=chat_type,
            text=lookup_text,
            telegram_message_id=10,
        )
    )
    assert lookup.kind == "reply"
    assert "Юйкун" in lookup.messages[0].text
    reply_agent.draft = ReplyDraft(text=LEAKED_MINI_MENU, language="uk")
    result = await turns.handle(
        turn(
            chat_id=chat_id,
            chat_type=chat_type,
            text=menu_ask,
            telegram_message_id=11,
        )
    )
    assert result.kind == "reply"
    return result.messages[0].text, reply_agent


@pytest.mark.asyncio
@pytest.mark.parametrize("menu_ask", LIVE_ASKS)
async def test_private_character_menu_after_lookup_asks_which_roster(
    sessions, menu_ask: str
) -> None:
    delivered, reply = await _lookup_then_menu(
        sessions,
        menu_ask=menu_ask,
        chat_type="private",
        chat_id=7,
        lookup_text=YUKONG_LOOKUP,
    )
    expected = catalog("uk").CHARACTER_MENU_ASK_ROSTER
    assert delivered == expected
    assert delivered != LEAKED_MINI_MENU
    assert "Юйкун" not in delivered
    assert "V60" not in delivered
    assert reply.calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("menu_ask", LIVE_ASKS)
async def test_group_follow_up_character_menu_after_lookup_asks_which_roster(
    sessions, menu_ask: str
) -> None:
    delivered, reply = await _lookup_then_menu(
        sessions,
        menu_ask=menu_ask,
        chat_type="supergroup",
        chat_id=-100,
        lookup_text=YUKONG_LOOKUP,
    )
    expected = catalog("uk").CHARACTER_MENU_ASK_ROSTER
    assert delivered == expected
    assert "Юйкун" not in delivered
    assert "V60" not in delivered
    assert reply.calls == 1


@pytest.mark.asyncio
async def test_ordinary_chat_with_menu_and_characters_stays_chat(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    ordinary = "Можу розказати, якщо уточниш, про що саме."
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text=ordinary, language="uk")),
    )
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="Юко, вчора говорили про меню і персонажів",
        )
    )
    assert result.kind == "reply"
    assert result.messages[0].text == ordinary
    assert reply.calls == 1
    assert "character_menu" not in result.steps


@pytest.mark.asyncio
async def test_character_menu_reply_to_poll_draft_asks_which_roster(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    pending = PostgresPendingActionRepository(sessions)
    messages = PostgresMessageRepository(sessions)
    polls = PollService(pending, messages, FakePollDrafter(), client=FakePollClient())
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text=LEAKED_MINI_MENU, language="uk")),
    )
    turns._polls = polls
    drafted = await turns.handle(turn(text="Юко, зроби опитування"))
    assert drafted.poll_prompt is not None
    await polls.bind_prompts(drafted.poll_prompt.prompt_ids, 50, drafted.poll_prompt.reply_id, 50)
    result = await turns.handle(
        turn(
            text="меню з персонажами",
            telegram_message_id=11,
            reply_to_message_id=50,
            reply_to_user_id=99,
        )
    )
    assert result.kind == "reply"
    assert result.messages[0].text == catalog("uk").CHARACTER_MENU_ASK_ROSTER
    assert reply.calls == 0
    assert "character_menu" in result.steps
    assert await pending.list_open_for_owner(7, kind="poll_draft") == []
