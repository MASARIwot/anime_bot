"""One addressee check: Yuko, another member, or the room. Presence window for follow-ups."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from tests.yuko.helpers import build_turns, turn
from yuko.domain.addressee import ADDRESSEE, Addressee, AddressSignal, names_another_member
from yuko.domain.turn import Mention, TurnRequest
from yuko.repositories.users import PostgresUserRepository
from yuko.services.gate import ReplyClock, decide
from yuko.services.presence import PRESENCE_MAX_FOLLOW_UPS, PRESENCE_WINDOW, ConversationPresence

NOW = datetime(2026, 12, 22, 20, 0, 0)


def _group(**overrides) -> TurnRequest:
    base = dict(
        chat_id=-100,
        user_id=7,
        chat_type="supergroup",
        thread_id=0,
        text="просто розмова",
        bot_id=99,
        bot_username="yuko_bot",
        username="olya",
    )
    base.update(overrides)
    return TurnRequest(**base)


def _signal(request: TurnRequest, **kwargs) -> AddressSignal:
    return ADDRESSEE.resolve(request, **kwargs).signal


def test_lines_for_yuko() -> None:
    assert _signal(_group(text="а далі?"), replied_to_bot=True) is AddressSignal.REPLY
    assert _signal(_group(text="@yuko_bot що там", mentions=(Mention(username="yuko_bot"),))) is AddressSignal.MENTION
    assert _signal(_group(text="глянь", mentions=(Mention(user_id=99),))) is AddressSignal.MENTION
    assert _signal(_group(text="Юко, привіт")) is AddressSignal.NAME
    assert ADDRESSEE.resolve(_group(text="Юко, привіт")).is_yuko


def test_her_name_beats_a_reply_to_someone_else() -> None:
    verdict = ADDRESSEE.resolve(_group(text="Юко, що думаєш?", reply_to_message_id=12, reply_to_user_id=3))
    assert verdict.signal is AddressSignal.NAME


def test_lines_for_another_member() -> None:
    assert _signal(_group(text="згоден", reply_to_message_id=12, reply_to_user_id=3)) is AddressSignal.OTHER_REPLY
    assert _signal(_group(text="@sasha глянь", mentions=(Mention(username="sasha"),))) is AddressSignal.OTHER_MENTION
    assert _signal(_group(text="глянь", mentions=(Mention(user_id=3),))) is AddressSignal.OTHER_MENTION
    for text in (
        "Оль, ти така гарна на цьому фото",
        "Сашко, я тебе люблю, дякую за піцу",
        "які новини, Петре?",
        "порадь мені, Оль, серіал",
        "дякую, Іро!",
    ):
        verdict = ADDRESSEE.resolve(_group(text=text))
        assert verdict.addressee is Addressee.OTHER_MEMBER, text
        assert verdict.signal is AddressSignal.OTHER_NAME, text


def test_own_reply_and_forum_topic_root_are_not_another_member() -> None:
    own = ADDRESSEE.resolve(_group(text="і ще", reply_to_message_id=12, reply_to_user_id=7))
    assert own.addressee is Addressee.ROOM
    topic = ADDRESSEE.resolve(
        _group(text="а що там?", thread_id=500, reply_to_message_id=500, reply_to_user_id=3)
    )
    assert topic.addressee is Addressee.ROOM
    own_handle = ADDRESSEE.resolve(_group(text="це я @olya", mentions=(Mention(username="olya"),)))
    assert own_handle.addressee is Addressee.ROOM


def test_capitalized_words_that_are_not_names() -> None:
    for text in (
        "Ну, таке собі",
        "Слухай, а що там з сезоном",
        "Привіт, як справи",
        "Ой, забула",
        "дивлюсь Наруто вже третій раз",
        "Mushishi is such a calming show",
    ):
        assert names_another_member(text) is False, text


def test_room_calls_are_the_room() -> None:
    for text in ("обіймаю вас усіх, добраніч", "всім привіт", "Люди, хто дивився?", "hi everyone"):
        verdict = ADDRESSEE.resolve(_group(text=text), presence_open=True)
        assert verdict.addressee is Addressee.ROOM, text


def test_short_follow_up_needs_an_open_window() -> None:
    assert _signal(_group(text="а чому?"), presence_open=True) is AddressSignal.FOLLOW_UP
    assert _signal(_group(text="а чому?")) is AddressSignal.NONE
    long_line = "а взагалі я вчора дивилась новий сезон і там було дуже багато всього цікавого"
    assert _signal(_group(text=long_line), presence_open=True) is AddressSignal.NONE
    other = _group(text="а ти?", reply_to_message_id=12, reply_to_user_id=3)
    assert _signal(other, presence_open=True) is AddressSignal.OTHER_REPLY


def test_presence_window_expires_and_runs_out_of_follow_ups() -> None:
    presence = ConversationPresence()
    presence.open(-100, 0, 7, now=NOW)
    assert presence.is_open(-100, 0, 7, now=NOW + timedelta(seconds=30))
    assert not presence.is_open(-100, 0, 8, now=NOW)
    assert not presence.is_open(-100, 9, 7, now=NOW)
    assert not presence.is_open(-100, 0, 7, now=NOW + PRESENCE_WINDOW + timedelta(seconds=1))

    presence.open(-100, 0, 7, now=NOW)
    for i in range(PRESENCE_MAX_FOLLOW_UPS):
        assert presence.is_open(-100, 0, 7, now=NOW + timedelta(seconds=i))
        presence.note_follow_up(-100, 0, 7, now=NOW + timedelta(seconds=i))
    assert not presence.is_open(-100, 0, 7, now=NOW + timedelta(seconds=10))

    presence.open(-100, 0, 7, now=NOW + timedelta(seconds=20))
    assert presence.is_open(-100, 0, 7, now=NOW + timedelta(seconds=21))


def test_follow_up_keeps_the_window_warm() -> None:
    presence = ConversationPresence()
    presence.open(-100, 0, 7, now=NOW)
    presence.note_follow_up(-100, 0, 7, now=NOW + timedelta(seconds=100))
    assert presence.is_open(-100, 0, 7, now=NOW + timedelta(seconds=200))


def test_gate_follow_up_and_other_member() -> None:
    presence = ConversationPresence()
    presence.open(-100, 0, 7, now=NOW)
    soon = NOW + timedelta(seconds=20)
    follow_up = decide(_group(text="а щось коротше?"), presence=presence, now=soon)
    assert follow_up.should_reply is True
    assert follow_up.reason == "follow_up"
    assert decide(_group(text="а щось коротше?", user_id=8), presence=presence, now=soon).should_reply is False
    reply_elsewhere = decide(
        _group(text="а ти?", reply_to_message_id=12, reply_to_user_id=3), presence=presence, now=soon
    )
    assert reply_elsewhere.reason == "other_member"


def test_directed_keyword_for_another_member_stays_silent() -> None:
    clock = ReplyClock()
    for request in (
        _group(text="які новини, Петре?"),
        _group(text="порадь мені, Оль, серіал"),
        _group(text="@sasha порадь аніме", mentions=(Mention(username="sasha"),)),
        _group(text="які новини?", mentions=(Mention(user_id=3),)),
        _group(text="порадь аніме", reply_to_message_id=12, reply_to_user_id=3),
        _group(text="що нового в іграх?", reply_to_message_id=12, reply_to_user_id=3),
    ):
        decision = decide(request, clock=clock, now=NOW)
        assert decision.should_reply is False, request.text
        assert decision.reason == "other_member", request.text
    assert decide(_group(text="що нового в іграх?"), clock=clock, now=NOW).reason == "keyword"
    assert decide(_group(text="Юко, які новини?"), clock=clock, now=NOW).reason == "name"


@pytest.mark.asyncio
async def test_short_follow_ups_reach_her_until_the_window_runs_out(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    turns, reply, _intent, _vibe = await build_turns(sessions)

    opener = await turns.handle(turn(text="Юко, порадь аніме", telegram_message_id=100))
    assert opener.kind == "reply"
    assert reply.calls == 1

    for i, text in enumerate(("а щось коротше?", "а чому?", "а ще?")):
        result = await turns.handle(turn(text=text, telegram_message_id=101 + i))
        assert result.kind == "reply", text
    assert reply.calls == 1 + PRESENCE_MAX_FOLLOW_UPS

    spent = await turns.handle(turn(text="а далі?", telegram_message_id=110))
    assert spent.kind == "silence"

    stranger = await turns.handle(turn(text="а чому?", user_id=8, telegram_message_id=111))
    assert stranger.kind == "silence"
    assert reply.calls == 1 + PRESENCE_MAX_FOLLOW_UPS


@pytest.mark.asyncio
async def test_line_for_another_member_stays_silent_mid_conversation(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    await turns.handle(turn(text="Юко, привіт", telegram_message_id=120))
    for i, request in enumerate(
        (
            turn(text="Сашко, а ти?", telegram_message_id=121),
            turn(text="згодна", reply_to_message_id=50, reply_to_user_id=3, telegram_message_id=122),
            turn(text="@sasha глянь", mentions=(Mention(username="sasha"),), telegram_message_id=123),
        )
    ):
        result = await turns.handle(request)
        assert result.kind == "silence", i
    assert reply.calls == 1
