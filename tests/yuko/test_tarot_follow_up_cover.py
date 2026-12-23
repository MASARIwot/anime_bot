"""A follow-up about a dealt spread names every dealt card (#144, #138).

Live on 0db0dc8 in a group: «Юко що думаєш ?» as a reply to the spread
Минуле — Блазень (перевернута), Зараз — Четвірка Жезлів (перевернута),
Далі — Паж Мечів answered about the mood and Ukraine but named only Паж Мечів.
The model had the whole spread; nothing checked what it sent back.
"""

from __future__ import annotations

import pytest

from tests.yuko.fakes import FakeReply
from tests.yuko.test_taro_command import _feed, _message, bot  # noqa: F401
from tests.yuko.test_tarot_analysis import (
    CARDS,
    GROUP,
    LIVE_ASK,
    LIVE_QUESTION,
    _sent_photo_id,
    _wire_spread_bot,
)
from tests.yuko.test_tarot_follow_up import _bury_history, _dealt, _reply_to_bot_photo, _whole_answer
from yuko.data.tarot import FULL_DECK
from yuko.domain.tarot import TAROT_SPREAD_KIND, DealtCard, DealtSpread, TarotQuestion
from yuko.domain.turn import ReplyDraft
from yuko.services.tarot_follow_up import TarotFollowUpCover
from yuko.services.tarot_guard import TarotCardMentions
from yuko.services.tarot_reader import MOOD_LINE_UK, TarotReader
from yuko.telegram.handlers import messages

LIVE_144 = DealtSpread(
    cards=(
        DealtCard(key="00", reversed=True),
        DealtCard(key="wands-04", reversed=True),
        DealtCard(key="swords-11", reversed=False),
    ),
    question=TarotQuestion(text=LIVE_QUESTION, yes_no=False),
    language="uk",
)
LIVE_144_LABELS = (
    "Минуле — Блазень (перевернута)",
    "Зараз — Четвірка Жезлів (перевернута)",
    "Далі — Паж Мечів",
)


def _one_card_reply(title: str) -> str:
    """The live #144 reply shape: mood, next week, Ukraine, and one card."""
    return (
        "Я думаю, цей розклад радше про настрій, ніж про конкретні події: після відчуття застою "
        "важливо не хапатися за перший гучний сигнал, а перевіряти факти. "
        f"**{title}** тут — уважність і здорові запитання, не гарантія, що наступного тижня "
        "щось неодмінно станеться. Для новин про Україну краще спиратися на надійні джерела."
    )


def _cover() -> TarotFollowUpCover:
    return TarotFollowUpCover(TarotReader(CARDS), TarotCardMentions(FULL_DECK))


class _ScriptedReply(FakeReply):
    """Returns the scripted texts in order and keeps every prompt it was given."""

    def __init__(self, *texts: str) -> None:
        super().__init__()
        self._texts = texts
        self.user_texts: list[str] = []

    async def generate(self, **kwargs) -> ReplyDraft:
        self.draft = ReplyDraft(text=self._texts[min(self.calls, len(self._texts) - 1)], language="uk")
        self.user_texts.append(str(kwargs.get("user_text") or ""))
        return await super().generate(**kwargs)


async def _follow_up(sessions, bot, script):  # noqa: F811
    """Deal the live ask in a group, bury it, then reply «Юко що думаєш ?» to the spread photo."""
    dp, _tarot, _callbacks, pending, messages_repo, _reply, _intent = await _wire_spread_bot(sessions)
    try:
        photos, _texts = await _feed(
            dp, bot, _message(text=LIVE_ASK, chat_id=GROUP, chat_type="supergroup", language_code="uk")
        )
    finally:
        messages.router._parent_router = None
    caption, sent_id = photos[0], _sent_photo_id(bot)
    action = (await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND))[0]
    dealt = _dealt(action)
    await _bury_history(messages_repo)
    reply = _ScriptedReply(*script(dealt))
    dp["turns"]._reply = reply
    try:
        follow_photos, texts = await _feed(dp, bot, _reply_to_bot_photo(sent_id=sent_id, caption=caption))
    finally:
        messages.router._parent_router = None
    assert follow_photos == []
    still_open = await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND)
    assert [item.payload["cards"] for item in still_open] == [action.payload["cards"]]
    return dealt, reply, texts, messages_repo


def _labels(dealt: list[tuple[str, bool]]) -> list[str]:
    positions = ("Минуле", "Зараз", "Далі")
    return [
        f"{position} — {title}{' (перевернута)' if reversed_ else ''}"
        for position, (title, reversed_) in zip(positions, dealt)
    ]


@pytest.mark.asyncio
async def test_a_model_reply_naming_one_card_twice_sends_the_recap_of_every_dealt_card(
    sessions, bot  # noqa: F811
) -> None:
    dealt, reply, texts, messages_repo = await _follow_up(
        sessions, bot, lambda dealt: (_one_card_reply(dealt[2][0]),)
    )

    assert reply.calls == 2
    for label in _labels(dealt)[:2]:
        assert label in reply.user_texts[1].split("rejected", 1)[1]
    sent = texts[-1]
    for label in _labels(dealt):
        assert label in sent
    assert f"«{LIVE_QUESTION}»" in sent
    assert MOOD_LINE_UK in sent
    assert "перевіряти факти" not in sent
    rows = await messages_repo.recent_in_thread(GROUP, 0, limit=1)
    assert rows[0].role == "assistant" and all(title in rows[0].content for title, _ in dealt)


@pytest.mark.asyncio
async def test_a_retry_that_names_every_card_is_sent(sessions, bot) -> None:  # noqa: F811
    dealt, reply, texts, _messages_repo = await _follow_up(
        sessions, bot, lambda dealt: (_one_card_reply(dealt[2][0]), _whole_answer(dealt))
    )
    assert reply.calls == 2
    assert all(title in texts[-1] for title, _ in dealt)
    assert "Далі — " in texts[-1] and "тиждень" in texts[-1]


@pytest.mark.asyncio
async def test_a_reply_naming_every_card_is_sent_after_one_call(sessions, bot) -> None:  # noqa: F811
    dealt, reply, texts, _messages_repo = await _follow_up(
        sessions, bot, lambda dealt: (_whole_answer(dealt),)
    )
    assert reply.calls == 1
    cue = reply.user_texts[0].rsplit("This reply is about the dealt spread", 1)[1]
    for label in _labels(dealt):
        assert label in cue
    assert f"«{LIVE_QUESTION}»" in cue
    assert all(title in texts[-1] for title, _ in dealt)


@pytest.mark.asyncio
async def test_a_reply_naming_a_card_outside_the_spread_is_retried(sessions, bot) -> None:  # noqa: F811
    def script(dealt):
        dealt_titles = {title for title, _ in dealt}
        stranger = next(card.title_uk for card in FULL_DECK if card.title_uk not in dealt_titles)
        return (f"{_whole_answer(dealt)} А ще тут видно {stranger}.", _whole_answer(dealt))

    _dealt_cards, reply, texts, _messages_repo = await _follow_up(sessions, bot, script)
    assert reply.calls == 2
    assert "not dealt" in reply.user_texts[1]
    assert "А ще тут видно" not in texts[-1]


@pytest.mark.asyncio
async def test_a_failed_reply_model_still_sends_the_recap(sessions, bot) -> None:  # noqa: F811
    dp, _tarot, _callbacks, pending, messages_repo, reply, _intent = await _wire_spread_bot(sessions)
    try:
        photos, _texts = await _feed(
            dp, bot, _message(text=LIVE_ASK, chat_id=GROUP, chat_type="supergroup", language_code="uk")
        )
    finally:
        messages.router._parent_router = None
    action = (await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND))[0]
    reply.error = RuntimeError("model down")
    try:
        _photos, texts = await _feed(
            dp, bot, _reply_to_bot_photo(sent_id=_sent_photo_id(bot), caption=photos[0])
        )
    finally:
        messages.router._parent_router = None
    assert reply.calls == 2
    assert all(label in texts[-1] for label in _labels(_dealt(action)))


@pytest.mark.asyncio
async def test_a_reply_to_a_whole_message_that_is_not_a_spread_is_not_checked(sessions) -> None:
    dp, _tarot, _callbacks, _pending, messages_repo, reply, _intent = await _wire_spread_bot(sessions)
    turns = dp["turns"]
    await turns.record_sent_reply(
        chat_id=GROUP, message_id=777, user_id=7, snippet="x", reply_context="Довгий текст без карт"
    )
    from tests.yuko.helpers import turn

    result = await turns.handle(
        turn(chat_id=GROUP, text="Юко що думаєш ?", reply_to_message_id=777, telegram_message_id=900)
    )
    assert reply.calls == 1
    assert result.messages[0].text == "MODEL_REPLY"
    assert "tarot_cover_retry" not in result.steps


def test_live_144_reply_misses_the_past_and_present_cards() -> None:
    coverage = _cover().coverage(_one_card_reply("Паж Мечів"), LIVE_144)
    assert coverage.missing == LIVE_144_LABELS[:2]
    assert not coverage.other_cards
    assert not coverage.complete


def test_a_reply_with_every_title_in_either_language_is_complete() -> None:
    cover = _cover()
    ukrainian = "Минуле — Блазень, перевернута. Зараз — Четвірка Жезлів, теж перевернута. Далі — Паж Мечів."
    english = "Past — The Fool, reversed. Now — Four of Wands, reversed. Next — Page of Swords."
    assert cover.coverage(ukrainian, LIVE_144).complete
    assert cover.coverage(english, LIVE_144).complete
    assert cover.coverage(f"{ukrainian} І трохи Смерті.", LIVE_144).other_cards


def test_live_144_recap_reads_every_card_and_the_question_without_a_model() -> None:
    recap = _cover().recap(LIVE_144)
    assert recap.splitlines()[:3] == list(LIVE_144_LABELS)
    assert f"«{LIVE_QUESTION}»" in recap
    assert MOOD_LINE_UK in recap
    assert "<" not in recap
    assert _cover().coverage(recap, LIVE_144).complete


def test_the_retry_note_names_what_was_missing_and_every_card() -> None:
    cover = _cover()
    note = cover.retry_note(LIVE_144, cover.coverage(_one_card_reply("Паж Мечів"), LIVE_144))
    head, tail = note.split("Write it again", 1)
    assert LIVE_144_LABELS[0] in head and LIVE_144_LABELS[1] in head and LIVE_144_LABELS[2] not in head
    assert all(label in tail for label in LIVE_144_LABELS)
    assert f"«{LIVE_QUESTION}»" in tail
