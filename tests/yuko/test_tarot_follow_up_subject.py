"""A follow-up deal that only says «що буде далі» keeps a collective subject (#170).

Found while fixing #166. After «Юко розкинь таро що очікувати наступного тижня
в Україні», «а тепер розкидай по вірогідностям що буде далі» stored the question
as «що буде далі» and treated it as personal, so the slot lines said «Зараз ти
маєш…» / «Далі ти зустрінеш…» even though the reading was still about Ukraine.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

import pytest

from tests.yuko.helpers import turn
from tests.yuko.test_taro_command import _feed, _message, bot  # noqa: F401
from tests.yuko.test_tarot_analysis import (
    GROUP,
    LIVE_ASK,
    LIVE_DEAL,
    LIVE_QUESTION,
    _SECOND_PERSON,
    _sent_photo_id,
    _wire_spread_bot,
)
from tests.yuko.test_tarot_follow_up import _reply_to_bot_photo
from tests.yuko.test_tarot_odds import LIVE_FOLLOW_UP
from yuko.domain.tarot import (
    TAROT_SPREAD_KIND,
    TarotQuestion,
    continue_follow_up_question,
    is_collective_question,
    parse_tarot_follow_up_deal,
    tarot_question,
)
from yuko.domain.watch import PendingAction
from yuko.services.tarot import TarotSpreadService
from yuko.services.tarot_reader import ODDS_LINE_UK
from yuko.telegram.handlers import messages

LIVE_CARRIED = "що буде далі в Україні"
_PERCENT = re.compile(r"\d+\s*%")


# --- Domain: carry the previous collective subject ------------------------------------


@pytest.mark.parametrize(
    ("asked", "previous", "carried"),
    [
        ("що буде далі", LIVE_QUESTION, LIVE_CARRIED),
        ("what happens next", "what to expect next week in Ukraine", "what happens next in Ukraine"),
        ("що буде далі", "що чекає у світі", "що буде далі у світі"),
        ("що буде далі", "що буде для нас наступного року", "що буде далі для нас"),
        ("що буде далі", "що чекає світ", "що чекає світ"),
        ("що буде далі", "що чекає мене на роботі", "що буде далі"),
        ("що чекає мене далі", LIVE_QUESTION, "що чекає мене далі"),
        ("що буде далі в Польщі", LIVE_QUESTION, "що буде далі в Польщі"),
        ("що буде далі у світі", LIVE_QUESTION, "що буде далі у світі"),
    ],
)
def test_a_subjectless_follow_up_keeps_the_previous_collective_subject(
    asked: str, previous: str, carried: str
) -> None:
    result = continue_follow_up_question(
        TarotQuestion(text=asked, yes_no=False),
        TarotQuestion(text=previous, yes_no=False),
    )
    assert result == TarotQuestion(text=carried, yes_no=False)
    if is_collective_question(previous) and "мене" not in asked:
        assert result is not None and result.collective


def test_the_live_follow_up_question_is_subjectless_until_the_subject_is_carried() -> None:
    asked = tarot_question(LIVE_FOLLOW_UP)
    previous = tarot_question(LIVE_ASK)
    assert asked == TarotQuestion(text="що буде далі", yes_no=False)
    assert asked is not None and not asked.collective
    assert previous is not None and previous.collective
    carried = continue_follow_up_question(asked, previous)
    assert carried == TarotQuestion(text=LIVE_CARRIED, yes_no=False)
    assert carried is not None and carried.collective


def test_a_follow_up_with_no_question_does_not_invent_one() -> None:
    previous = tarot_question(LIVE_ASK)
    assert continue_follow_up_question(None, previous) is None


def test_a_yes_no_follow_up_keeps_its_verdict_and_the_collective_subject() -> None:
    carried = continue_follow_up_question(
        TarotQuestion(text="чи буде далі", yes_no=True),
        tarot_question(LIVE_ASK),
    )
    assert carried == TarotQuestion(text="чи буде далі в Україні", yes_no=True)
    assert carried is not None and carried.collective


# --- Service: the new spread reads impersonally ---------------------------------------


class _Pending:
    def __init__(self) -> None:
        self.now = datetime.now(timezone.utc)
        self.actions: list[PendingAction] = []
        self._next = 1

    async def list_open_in_chat(self, chat_id: int, thread_id: int = 0, kind: str | None = None):
        assert kind == TAROT_SPREAD_KIND
        return [
            action
            for action in self.actions
            if action.chat_id == chat_id and action.thread_id == thread_id
        ]

    async def add(self, **kwargs):
        stored = PendingAction(
            id=f"s{self._next}",
            kind=kwargs["kind"],
            owner_user_id=kwargs.get("owner_user_id"),
            chat_id=kwargs["chat_id"],
            thread_id=kwargs.get("thread_id") or 0,
            payload=kwargs["payload"],
            prompt_message_id=None,
            expires_at=kwargs["expires_at"],
            consumed_at=None,
            created_at=self.now,
        )
        self._next += 1
        self.actions.append(stored)
        return stored


def _assert_collective_follow_up(caption: str) -> None:
    assert _SECOND_PERSON.search(caption) is None, caption
    assert "Зараз ти маєш" not in caption
    assert "Далі ти зустрінеш" not in caption
    assert f"на «{LIVE_CARRIED}»" in caption
    assert ODDS_LINE_UK in caption
    assert not _PERCENT.search(caption)


@pytest.mark.asyncio
async def test_open_view_follow_up_keeps_ukraine_and_the_collective_frames() -> None:
    pending = _Pending()
    service = TarotSpreadService(pending=pending)
    first = await service.open_view(
        turn(text=LIVE_ASK, chat_id=GROUP, telegram_message_id=1),
        language="uk",
        chat_id=GROUP,
    )
    assert first is not None
    follow = await service.open_view(
        turn(text=LIVE_FOLLOW_UP, chat_id=GROUP, telegram_message_id=2),
        language="uk",
        ask=parse_tarot_follow_up_deal(LIVE_FOLLOW_UP),
        chat_id=GROUP,
    )
    assert follow is not None
    stored = pending.actions[-1].payload["question"]
    assert stored == {"text": LIVE_CARRIED, "yes_no": False}
    now = service.view_for_dealt(
        service.dealt_from_payload(pending.actions[-1].payload),
        language="uk",
        page=1,
        question=service.question_from_payload(pending.actions[-1].payload),
        odds=True,
    )
    later = service.view_for_dealt(
        service.dealt_from_payload(pending.actions[-1].payload),
        language="uk",
        page=2,
        question=service.question_from_payload(pending.actions[-1].payload),
        odds=True,
    )
    assert now is not None and later is not None
    _assert_collective_follow_up(now.message.text)
    _assert_collective_follow_up(later.message.text)
    assert "<i>Зараз карти показують " in now.message.text
    assert "<i>Далі карти малюють " in later.message.text


@pytest.mark.asyncio
async def test_a_named_tarot_ask_does_not_inherit_the_previous_subject() -> None:
    pending = _Pending()
    service = TarotSpreadService(pending=pending)
    await service.open_view(
        turn(text=LIVE_ASK, chat_id=GROUP, telegram_message_id=1),
        language="uk",
        chat_id=GROUP,
    )
    named = await service.open_view(
        turn(text="Юко розкинь таро що буде далі", chat_id=GROUP, telegram_message_id=2),
        language="uk",
        chat_id=GROUP,
    )
    assert named is not None
    assert pending.actions[-1].payload["question"] == {"text": "що буде далі", "yes_no": False}


@pytest.mark.asyncio
async def test_a_personal_previous_spread_does_not_make_the_follow_up_collective() -> None:
    pending = _Pending()
    service = TarotSpreadService(pending=pending)
    await service.open_view(
        turn(text="розклади таро що чекає мене на роботі", chat_id=GROUP, telegram_message_id=1),
        language="uk",
        chat_id=GROUP,
    )
    follow = await service.open_view(
        turn(text="а тепер розкидай що буде далі", chat_id=GROUP, telegram_message_id=2),
        language="uk",
        ask=parse_tarot_follow_up_deal("а тепер розкидай що буде далі"),
        chat_id=GROUP,
    )
    assert follow is not None
    stored = pending.actions[-1].payload["question"]
    assert stored == {"text": "що буде далі", "yes_no": False}
    now = service.view_for_dealt(
        LIVE_DEAL,
        language="uk",
        page=1,
        question=service.question_from_payload(pending.actions[-1].payload),
    )
    assert now is not None
    assert "<i>Зараз ти маєш " in now.message.text


# --- Whole turns -----------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("as_reply_to_spread", [False, True])
async def test_live_follow_up_keeps_the_collective_subject_through_the_turn(
    sessions, bot, as_reply_to_spread: bool  # noqa: F811
) -> None:
    dp, _tarot, callbacks, pending, _messages_repo, reply, _intent = await _wire_spread_bot(sessions)
    try:
        photos, _texts = await _feed(
            dp, bot, _message(text=LIVE_ASK, chat_id=GROUP, chat_type="supergroup", language_code="uk")
        )
        assert len(photos) == 1
        follow_up = (
            _reply_to_bot_photo(
                sent_id=_sent_photo_id(bot), caption=photos[0], text=LIVE_FOLLOW_UP
            )
            if as_reply_to_spread
            else _message(
                text=f"Юко {LIVE_FOLLOW_UP}",
                chat_id=GROUP,
                chat_type="supergroup",
                language_code="uk",
                message_id=99,
            )
        )
        photos, texts = await _feed(dp, bot, follow_up)
    finally:
        messages.router._parent_router = None

    assert texts == []
    assert reply.calls == 0
    assert len(photos) == 1
    spreads = await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND)
    assert len(spreads) == 2
    newest = spreads[-1]
    assert newest.payload["question"] == {"text": LIVE_CARRIED, "yes_no": False}
    flipped = await callbacks.handle(
        f"cb:{newest.id}:p1", actor_id=8, chat_id=GROUP, message_id=_sent_photo_id(bot)
    )
    _assert_collective_follow_up(flipped.photo_caption)
    assert "<i>Зараз карти показують " in flipped.photo_caption
    later = await callbacks.handle(
        f"cb:{newest.id}:p2", actor_id=8, chat_id=GROUP, message_id=_sent_photo_id(bot)
    )
    _assert_collective_follow_up(later.photo_caption)
    assert "<i>Далі карти малюють " in later.photo_caption
