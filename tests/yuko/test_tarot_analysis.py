"""Whole-spread answers, follow-up context, and the opt-in «Аналіз Юко» (#138).

Live failure on f8d7ca3: «Юко розкинь таро що очікувати наступного тижня в
Україні» dealt Туз Кубків → Королева Пентаклів (перевернута) → Лицар Жезлів.
The answer read only the last card («справа рушить») next to its own step
«не зриватися без потреби», «Разом» said «Турбота ще тримає» over a reversed
Queen, and a reply to the photo saw only the first 200 characters (card one).
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram import Dispatcher

from tests.yuko.fakes import FakeIntent, FakeReply, FakeSensitivity
from tests.yuko.helpers import build_turns, stepping_clock, turn
from tests.yuko.test_taro_command import _feed, _message, _RecordingSession, bot  # noqa: F401
from yuko.agents.tarot_analysis import analysis_prompt
from yuko.data.tarot import FULL_DECK
from yuko.data.tarot_reading import (
    ANSWER_TONE_EN,
    ANSWER_TONE_UK,
    PACE_LEAN_EN,
    PACE_LEAN_UK,
    SPREAD_CUES,
    Pace,
    step_pace,
)
from yuko.data.tarot_reversed import REVERSED_MEANINGS
from yuko.domain.tarot import (
    TAROT_SPREAD_KIND,
    DealtCard,
    TarotAnalysisInput,
    TarotQuestion,
    deal_from_seed,
    is_collective_question,
    tarot_question,
)
from yuko.domain.replied import RepliedBotMessage
from yuko.domain.turn import ReplyDraft
from yuko.i18n import en, uk
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.prompt_rules import PostgresPromptRuleRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.callbacks import CallbackService
from yuko.services.gate import decide
from yuko.services.memory import MemoryService
from yuko.services.persona import PersonaBuilder
from yuko.services.privacy import PrivacyService
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.services.tarot import TarotSpreadService
from yuko.services.tarot_analysis import TarotAnalysisGuard, TarotAnalysisService
from yuko.services.tarot_reader import MOOD_LINE_UK, TarotReader
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers import commands, messages
from yuko.telegram.presenters.callback_delivery import deliver_reply

LIVE_ASK = "Юко розкинь таро що очікувати наступного тижня в Україні"
LIVE_QUESTION = "що очікувати наступного тижня в Україні"
LIVE_DEAL = (
    DealtCard(key="cups-01", reversed=False),
    DealtCard(key="pentacles-13", reversed=True),
    DealtCard(key="wands-12", reversed=False),
)
GROUP = -1001393208724
CARDS = {card.key: card for card in FULL_DECK}
KEYS = tuple(CARDS)
LIVE_TITLES_UK = ("Туз Кубків", "Королева Пентаклів", "Лицар Жезлів")
GOOD_ANALYSIS = (
    "Минуле — Туз Кубків: тепло, на якому все трималося. "
    "Зараз — Королева Пентаклів, перевернута: побут хиткий. "
    "Далі — Лицар Жезлів: швидкий рух. Тиждень радше неспокійний, і тепло минулого стане в пригоді. "
    "Це настрій карт, а не прогноз подій."
)
_SECOND_PERSON = re.compile(r"(?<![\w'])(?:ти|тебе|тобі|твій|твоя|твоє|твої|форсуй|дай)(?![\w'])", re.I)


def _reader() -> TarotReader:
    return TarotReader(CARDS)


# --- A. The template answer reads every card ----------------------------------------


def test_live_spread_answer_reads_all_three_cards_and_never_contradicts_its_step() -> None:
    service = TarotSpreadService()
    answer = service.answer_for(LIVE_DEAL, tarot_question(LIVE_ASK), language="uk")
    assert "справа рушить" not in answer
    assert "не зриватися без потреби" in answer
    assert ": краще не поспішати." in answer
    assert SPREAD_CUES["cups-01"].hold_uk in answer
    assert SPREAD_CUES["pentacles-13"].hold_rev_uk in answer
    assert SPREAD_CUES["wands-12"].hold_uk in answer
    caption = service.view_for_dealt(
        LIVE_DEAL, language="uk", question=tarot_question(LIVE_ASK)
    ).message.text
    assert "справа рушить" not in caption
    assert caption.count("не зриватися без потреби") == 1


def _tones(english: bool) -> tuple[set[str], set[str]]:
    """Every lean phrase that says go, and every one that says hold back."""
    tones = ANSWER_TONE_EN if english else ANSWER_TONE_UK
    pace_lean = PACE_LEAN_EN if english else PACE_LEAN_UK
    go = {pace_lean[Pace.GO], tones["motion"][0], tones["start"][0], tones["choice"][0]}
    hold = {
        pace_lean[Pace.HOLD],
        tones["pause"][0],
        tones["pause"][1],
        tones["motion"][1],
        tones["start"][1],
        tones["fog"][0],
        tones["fog"][1],
    }
    return go, hold


@pytest.mark.parametrize("language", ["uk", "en"])
def test_no_cue_pairs_a_go_lean_with_a_hold_step_or_the_reverse(language: str) -> None:
    english = language == "en"
    reader = _reader()
    go, hold = _tones(english)
    for key in KEYS:
        for flipped in (False, True):
            hit = DealtCard(key=key, reversed=flipped)
            lean = reader.lean(hit, english=english)
            pace = step_pace(key, flipped)
            assert lean, (key, flipped)
            if pace is Pace.HOLD:
                assert lean not in go, (key, flipped, lean)
            if pace is Pace.GO:
                assert lean not in hold, (key, flipped, lean)
            one = reader.synthesis((hit,), language=language)
            if pace is Pace.HOLD:
                assert not any(f"{tone};" in one for tone in go), (key, flipped, one)


def test_live_knight_upright_is_a_hold_step() -> None:
    assert step_pace("wands-12", False) is Pace.HOLD
    assert step_pace("06", True) is Pace.GO  # «не тікати від рішення» is a go-step


def test_yes_no_keeps_its_verdict() -> None:
    service = TarotSpreadService()
    question = TarotQuestion(text="чи здам я іспит", yes_no=True)
    upright = tuple(DealtCard(key=key, reversed=False) for key in ("19", "17", "21"))
    assert ": так. " in service.answer_for(upright, question, language="uk")


# --- A. «Разом» reads sides, not only motifs -----------------------------------------


def test_same_motif_on_a_different_side_is_a_change_not_still_holding() -> None:
    reader = _reader()
    flipped = reader.synthesis(LIVE_DEAL, language="uk")
    assert "ще тримає" not in flipped
    assert "Турбота тримає минуле, а зараз хитається" in flipped
    assert "still holds" not in reader.synthesis(LIVE_DEAL, language="en")
    upright = (
        DealtCard(key="cups-01", reversed=False),
        DealtCard(key="pentacles-13", reversed=False),
        DealtCard(key="wands-12", reversed=False),
    )
    assert "Турбота ще тримає і минуле, і теперішнє" in reader.synthesis(upright, language="uk")
    assert "still holds both the past and the present" in reader.synthesis(upright, language="en")
    both = (
        DealtCard(key="cups-01", reversed=True),
        DealtCard(key="pentacles-13", reversed=True),
        DealtCard(key="wands-12", reversed=False),
    )
    assert "ще тримає" not in reader.synthesis(both, language="uk")


# --- A. Collective questions speak impersonally --------------------------------------


@pytest.mark.parametrize(
    ("text", "collective"),
    [
        (LIVE_QUESTION, True),
        ("що чекає у світі", True),
        ("що буде для нас наступного року", True),
        ("what awaits the world next year", True),
        ("що чекає мене на роботі", False),
        ("коли ти знайдеш роботу", False),
        ("чи здам я іспит", False),
        ("що чекає завтра", False),
    ],
)
def test_collective_question_detection(text: str, collective: bool) -> None:
    assert is_collective_question(text) is collective


def test_collective_question_has_no_personal_frames_and_ends_with_the_mood_line() -> None:
    service = TarotSpreadService()
    question = tarot_question(LIVE_ASK)
    assert question is not None and question.collective
    for page in range(3):
        caption = service.view_for_dealt(LIVE_DEAL, language="uk", page=page, question=question).message.text
        assert _SECOND_PERSON.search(caption) is None, caption
        assert caption.split("\n")[-1] == MOOD_LINE_UK
    two_reversed = (
        DealtCard(key="cups-01", reversed=True),
        DealtCard(key="pentacles-13", reversed=True),
        DealtCard(key="wands-12", reversed=False),
    )
    caption = service.view_for_dealt(two_reversed, language="uk", question=question).message.text
    assert _SECOND_PERSON.search(caption) is None, caption


def test_personal_question_keeps_personal_frames() -> None:
    service = TarotSpreadService()
    question = tarot_question("розклади таро що чекає мене на роботі")
    assert question == TarotQuestion(text="що чекає мене на роботі", yes_no=False)
    assert not question.collective
    now = service.view_for_dealt(LIVE_DEAL, language="uk", page=1, question=question).message.text
    assert "<i>Зараз ти маєш " in now
    assert MOOD_LINE_UK not in now


# --- B. Follow-ups see the whole spread ---------------------------------------------


def _assert_whole_spread(snippet: str, titles: list[str], question: str) -> None:
    for title in titles:
        assert title in snippet
    assert "(перевернута)" in snippet
    assert f"«{question}»" in snippet
    assert "Відповідь на " in snippet


async def _wire_spread_bot(sessions, analyst=None, clock=None):
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    pending = PostgresPendingActionRepository(sessions)
    turns, reply, intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent("none"),
        reply=FakeReply(ReplyDraft(text="MODEL_REPLY", language="uk")),
    )
    tarot = TarotSpreadService(
        pending=pending, clock=clock or stepping_clock(), analysis_enabled=True
    )
    turns._tarot_spread = tarot
    messages_repo = PostgresMessageRepository(sessions)
    analysis = TarotAnalysisService(
        analyst or _FakeAnalyst(GOOD_ANALYSIS),
        spreads=tarot,
        pending=pending,
        messages=messages_repo,
        guard=TarotAnalysisGuard(FULL_DECK),
    )
    callbacks = CallbackService(
        pending,
        MemoryService(PostgresFactRepository(sessions), pending, FakeSensitivity()),
        PrivacyService(users),
        users,
        tarot_spread=tarot,
        tarot_analysis=analysis,
    )
    commands.router._parent_router = None
    messages.router._parent_router = None
    dp = Dispatcher()
    dp["bot_identity"] = BotIdentity(id=106101106, username="mvsyukobot")
    dp["turns"] = turns
    dp["tarot_spread"] = tarot
    dp["commands"] = SimpleNamespace(
        language_for=AsyncMock(return_value="uk"),
    )
    dp["stickers"] = StickerCatalog.load()
    dp["sticker_cooldown"] = StickerCooldown()
    dp["memory"] = None
    dp["privacy"] = None
    dp.include_router(messages.router)
    return dp, tarot, callbacks, pending, messages_repo, reply, intent


def _sent_photo_id(bot) -> int:
    recorder: _RecordingSession = bot._session_recorder
    return recorder._next_id


@pytest.mark.asyncio
async def test_reply_to_a_spread_sees_every_card_side_and_question_after_flips(
    sessions, bot  # noqa: F811
) -> None:
    dp, tarot, callbacks, pending, messages_repo, reply, intent = await _wire_spread_bot(sessions)
    try:
        photos, _texts = await _feed(
            dp, bot, _message(text=LIVE_ASK, chat_id=GROUP, chat_type="supergroup", language_code="uk")
        )
    finally:
        messages.router._parent_router = None
    assert len(photos) == 1
    sent_id = _sent_photo_id(bot)
    action = (await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND))[0]
    assert action.prompt_message_id == sent_id
    titles = [CARDS[item["key"]].title_uk for item in action.payload["cards"]]
    question = action.payload["question"]["text"]
    assert question == LIVE_QUESTION
    stored = await messages_repo.get_bot_message(GROUP, sent_id)
    assert stored is not None
    for title in titles:
        assert title in stored.snippet
    assert f"«{question}»" in stored.snippet
    assert "Відповідь на " in stored.snippet
    for item, title in zip(action.payload["cards"], titles):
        assert (f"{title} (перевернута)" in stored.snippet) is bool(item["reversed"])
    assert len(stored.snippet) > 200
    for verb in ("p1", "p2"):
        flipped = await callbacks.handle(
            f"cb:{action.id}:{verb}", actor_id=8, chat_id=GROUP, message_id=sent_id
        )
        assert flipped.photo_caption
        after = await messages_repo.get_bot_message(GROUP, sent_id)
        assert after is not None and after.snippet == stored.snippet
    follow_up = turn(
        text="Юко що думаєш ?",
        chat_id=GROUP,
        reply_to_message_id=sent_id,
        reply_to_user_id=106101106,
        bot_id=106101106,
    )
    replied = RepliedBotMessage.from_stored(stored)
    decision = decide(follow_up, replied=replied, replied_to_bot_message=True)
    assert decision.should_reply
    for title in titles:
        assert title in replied.cue()
    assert reply.calls == 0 and intent.calls == 0


@pytest.mark.asyncio
async def test_live_deal_snippet_has_the_reversed_queen(sessions) -> None:
    """The exact live deal, recorded the way send.py records a sent spread."""
    turns, _reply, _intent, _vibe = await build_turns(sessions)
    view = TarotSpreadService().view_for_dealt(
        LIVE_DEAL, language="uk", question=tarot_question(LIVE_ASK)
    )
    await turns.record_sent_reply(
        chat_id=GROUP,
        message_id=9001,
        user_id=7,
        snippet=view.message.text,
        reply_context=view.message.reply_context,
    )
    stored = await PostgresMessageRepository(sessions).get_bot_message(GROUP, 9001)
    assert stored is not None
    _assert_whole_spread(stored.snippet, list(LIVE_TITLES_UK), LIVE_QUESTION)
    assert "Королева Пентаклів (перевернута)" in stored.snippet
    await turns.record_sent_reply(chat_id=GROUP, message_id=9002, user_id=7, snippet="x" * 500)
    plain = await PostgresMessageRepository(sessions).get_bot_message(GROUP, 9002)
    assert plain is not None and len(plain.snippet) == 200


@pytest.mark.asyncio
async def test_persona_asks_for_the_whole_spread_and_the_original_question(sessions) -> None:
    builder = PersonaBuilder(
        PostgresPromptRuleRepository(sessions),
        PostgresMenuRepository(sessions),
        StickerCatalog.load(),
    )
    prompt = await builder.build(chat_type="supergroup", language="uk", vibe=None, context="")
    assert "read the whole spread: every card with its" in prompt
    assert "position and side (upright or reversed), then answer the original question" in prompt
    assert "Never re-deal, change, drop," in prompt


# --- C. The «Аналіз Юко» button ------------------------------------------------------


def test_analysis_label_in_both_languages() -> None:
    assert uk.TAROT_ANALYSIS == "Аналіз Юко"
    assert en.TAROT_ANALYSIS == "Yuko's analysis"


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["uk", "en"])
async def test_analysis_button_is_on_every_page_of_a_three_card_spread(sessions, language: str) -> None:
    pending = PostgresPendingActionRepository(sessions)
    tarot = TarotSpreadService(pending=pending, clock=stepping_clock(), analysis_enabled=True)
    view = await tarot.open_view(
        turn(text=LIVE_ASK, chat_id=GROUP), language=language, chat_id=GROUP
    )
    assert view is not None and view.screen is not None and view.prompt is not None
    label = uk.TAROT_ANALYSIS if language == "uk" else en.TAROT_ANALYSIS
    assert view.screen.rows[2] == (
        type(view.screen.rows[0][0])(text=label, callback_data=f"cb:{view.prompt.action_id}:a"),
    )
    await tarot.bind(view.prompt.action_id, 501)
    stored = await pending.get(view.prompt.action_id)
    for verb in ("p1", "p2", "p0"):
        flipped = await tarot.flip(
            stored.payload,
            verb,
            action_id=stored.id,
            language=language,
            message_id=501,
            prompt_message_id=501,
        )
        assert flipped.post is not None
        assert [button.text for button in flipped.post.rows[2]] == [label]


@pytest.mark.asyncio
async def test_no_analysis_button_on_repeats_daily_one_card_or_without_a_model(sessions) -> None:
    pending = PostgresPendingActionRepository(sessions)
    fixed = datetime(2026, 12, 22, 20, 0, tzinfo=timezone.utc)
    tarot = TarotSpreadService(pending=pending, clock=lambda: fixed, analysis_enabled=True)
    first = await tarot.open_view(turn(text=LIVE_ASK, chat_id=GROUP, telegram_message_id=1), language="uk", chat_id=GROUP)
    assert first is not None and first.screen is not None
    repeat = await tarot.open_view(turn(text="кинь таро", chat_id=GROUP, telegram_message_id=2), language="uk", chat_id=GROUP)
    assert repeat is not None and repeat.repeat and repeat.screen is None
    stepping = TarotSpreadService(pending=pending, clock=stepping_clock(), analysis_enabled=True)
    daily = await stepping.open_view(turn(text="Юко, карта дня", chat_id=GROUP), language="uk", chat_id=GROUP)
    assert daily is not None and daily.screen is None
    one = await stepping.open_view(turn(text="витягни одну карту таро", chat_id=GROUP), language="uk", chat_id=GROUP)
    assert one is not None and one.screen is None
    no_model = TarotSpreadService(pending=pending, clock=stepping_clock())
    plain = await no_model.open_view(turn(text=LIVE_ASK, chat_id=GROUP), language="uk", chat_id=GROUP)
    assert plain is not None and plain.screen is not None
    labels = [button.text for row in plain.screen.rows for button in row]
    assert uk.TAROT_ANALYSIS not in labels


# --- C. The press -----------------------------------------------------------------


class _FakeAnalyst:
    def __init__(self, *replies: str | BaseException, delay: float = 0.0) -> None:
        self._replies = list(replies)
        self.calls = 0
        self.inputs: list[TarotAnalysisInput] = []
        self._delay = delay

    async def analyze(self, reading: TarotAnalysisInput) -> str:
        self.calls += 1
        self.inputs.append(reading)
        if self._delay:
            await asyncio.sleep(self._delay)
        answer = self._replies.pop(0) if len(self._replies) > 1 else self._replies[0]
        if isinstance(answer, BaseException):
            raise answer
        return answer


async def _spread_action(sessions, analyst: _FakeAnalyst, *, timeout: float = 5.0, message_id: int = 777):
    pending = PostgresPendingActionRepository(sessions)
    users = PostgresUserRepository(sessions)
    messages_repo = PostgresMessageRepository(sessions)
    tarot = TarotSpreadService(pending=pending, clock=stepping_clock(), analysis_enabled=True)
    analysis = TarotAnalysisService(
        analyst,
        spreads=tarot,
        pending=pending,
        messages=messages_repo,
        guard=TarotAnalysisGuard(FULL_DECK),
        timeout_seconds=timeout,
    )
    callbacks = CallbackService(
        pending,
        MemoryService(PostgresFactRepository(sessions), pending, FakeSensitivity()),
        PrivacyService(users),
        users,
        tarot_spread=tarot,
        tarot_analysis=analysis,
    )
    stored = await pending.add(
        kind=TAROT_SPREAD_KIND,
        chat_id=GROUP,
        owner_user_id=None,
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        payload={
            "language": "uk",
            "count": 3,
            "cards": [{"key": hit.key, "reversed": hit.reversed} for hit in LIVE_DEAL],
            "question": {"text": LIVE_QUESTION, "yes_no": False},
        },
        prompt_message_id=message_id,
    )
    return callbacks, pending, messages_repo, stored


def _telegram_message(sent_id: int = 901, *, error: Exception | None = None):
    reply = AsyncMock(side_effect=error) if error else AsyncMock(return_value=SimpleNamespace(message_id=sent_id))
    return SimpleNamespace(reply=reply)


async def _press(callbacks: CallbackService, action_id: str, *, message_id: int = 777, actor_id: int = 8):
    return await callbacks.handle(
        f"cb:{action_id}:a", actor_id=actor_id, chat_id=GROUP, message_id=message_id
    )


@pytest.mark.asyncio
async def test_analysis_input_has_every_position_title_side_meaning_and_the_question(sessions) -> None:
    analyst = _FakeAnalyst(GOOD_ANALYSIS)
    callbacks, _pending, _messages, stored = await _spread_action(sessions, analyst)
    await _press(callbacks, stored.id)
    assert analyst.calls == 1
    reading = analyst.inputs[0]
    assert reading.language == "uk"
    assert reading.question == TarotQuestion(text=LIVE_QUESTION, yes_no=False)
    assert [card.position for card in reading.cards] == ["Минуле", "Зараз", "Далі"]
    assert [card.title for card in reading.cards] == list(LIVE_TITLES_UK)
    assert [card.reversed for card in reading.cards] == [False, True, False]
    assert reading.cards[0].meaning == CARDS["cups-01"].blurb_uk
    assert reading.cards[1].meaning == REVERSED_MEANINGS["pentacles-13"].uk
    assert reading.cards[1].arcana.startswith("Пентаклі")
    assert reading.together.startswith("Разом: Туз Кубків → ")
    assert reading.answer.startswith(f"Відповідь на «{LIVE_QUESTION}»")
    prompt = analysis_prompt(reading)
    assert f"Question (open): {LIVE_QUESTION}" in prompt
    for position, title in zip(("Минуле", "Зараз", "Далі"), LIVE_TITLES_UK):
        assert f"- {position} — {title} (" in prompt
    assert "Королева Пентаклів (reversed)" in prompt
    assert "Туз Кубків (upright)" in prompt
    assert REVERSED_MEANINGS["pentacles-13"].uk in prompt
    assert "Template answer: " in prompt


@pytest.mark.asyncio
async def test_first_press_replies_once_and_caches_then_second_press_only_toasts(sessions) -> None:
    analyst = _FakeAnalyst(GOOD_ANALYSIS)
    callbacks, pending, messages_repo, stored = await _spread_action(sessions, analyst)
    first = await _press(callbacks, stored.id)
    assert first.reply is not None and first.reply.text == GOOD_ANALYSIS
    assert first.photo_caption is None and first.edit is None
    telegram = _telegram_message(901)
    await deliver_reply(telegram, first.reply)
    telegram.reply.assert_awaited_once()
    cached = await pending.get(stored.id)
    assert cached.payload["analysis"] == GOOD_ANALYSIS
    assert cached.payload["cards"] == stored.payload["cards"]
    history = await messages_repo.recent_in_thread(GROUP, 0)
    assert any(row.role == "assistant" and GOOD_ANALYSIS in row.content for row in history)
    bot_row = await messages_repo.get_bot_message(GROUP, 901)
    assert bot_row is not None and bot_row.snippet == GOOD_ANALYSIS
    second = await _press(callbacks, stored.id, actor_id=9)
    assert second.reply is None
    assert second.toast == uk.TAROT_ANALYSIS_DONE
    assert analyst.calls == 1


@pytest.mark.asyncio
async def test_parallel_taps_make_one_model_call(sessions) -> None:
    analyst = _FakeAnalyst(GOOD_ANALYSIS, delay=0.05)
    callbacks, _pending, _messages, stored = await _spread_action(sessions, analyst)
    first, second = await asyncio.gather(_press(callbacks, stored.id), _press(callbacks, stored.id))
    outcomes = [first, second]
    assert sum(1 for outcome in outcomes if outcome.reply is not None) == 1
    assert any(outcome.toast == uk.TAROT_ANALYSIS_BUSY for outcome in outcomes)
    assert analyst.calls == 1


@pytest.mark.asyncio
async def test_stale_message_or_expired_action_is_callback_expired(sessions) -> None:
    analyst = _FakeAnalyst(GOOD_ANALYSIS)
    callbacks, pending, _messages, stored = await _spread_action(sessions, analyst)
    stale = await _press(callbacks, stored.id, message_id=778)
    assert stale.toast == uk.CALLBACK_EXPIRED and stale.reply is None
    expired = await pending.add(
        kind=TAROT_SPREAD_KIND,
        chat_id=GROUP,
        owner_user_id=None,
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        payload=stored.payload,
        prompt_message_id=777,
    )
    late = await _press(callbacks, expired.id)
    assert late.toast == uk.CALLBACK_EXPIRED and late.reply is None
    assert analyst.calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad",
    [
        GOOD_ANALYSIS + " А Вежа підказує, що буде злам.",  # a card outside the spread
        GOOD_ANALYSIS.replace("Лицар Жезлів", "наступна карта"),  # a dealt card left out
        "",
    ],
)
async def test_guard_rejects_a_reply_with_a_foreign_or_missing_card(sessions, bad: str) -> None:
    analyst = _FakeAnalyst(bad, GOOD_ANALYSIS)
    callbacks, pending, messages_repo, stored = await _spread_action(sessions, analyst)
    outcome = await _press(callbacks, stored.id)
    assert outcome.reply is None
    assert outcome.toast == uk.TAROT_ANALYSIS_FAILED
    assert "analysis" not in (await pending.get(stored.id)).payload
    assert not await messages_repo.recent_in_thread(GROUP, 0)
    retry = await _press(callbacks, stored.id)
    assert retry.reply is not None and analyst.calls == 2


@pytest.mark.asyncio
async def test_model_timeout_toasts_and_the_button_still_works(sessions) -> None:
    slow = _FakeAnalyst(GOOD_ANALYSIS, delay=0.5)
    callbacks, _pending, _messages, stored = await _spread_action(sessions, slow, timeout=0.05)
    outcome = await _press(callbacks, stored.id)
    assert outcome.reply is None and outcome.toast == uk.TAROT_ANALYSIS_FAILED
    slow._delay = 0.0
    again = await _press(callbacks, stored.id)
    assert again.reply is not None


@pytest.mark.asyncio
async def test_model_error_and_a_failed_send_keep_the_button_usable(sessions) -> None:
    analyst = _FakeAnalyst(RuntimeError("model down"), GOOD_ANALYSIS)
    callbacks, pending, _messages, stored = await _spread_action(sessions, analyst)
    assert (await _press(callbacks, stored.id)).toast == uk.TAROT_ANALYSIS_FAILED
    ready = await _press(callbacks, stored.id)
    assert ready.reply is not None
    await deliver_reply(_telegram_message(error=RuntimeError("telegram")), ready.reply)
    assert "analysis" not in (await pending.get(stored.id)).payload
    retry = await _press(callbacks, stored.id)
    assert retry.reply is not None


@pytest.mark.asyncio
async def test_callback_handler_replies_to_the_spread_message_and_caches(sessions) -> None:
    from yuko.telegram.handlers.callbacks import handle_callback

    analyst = _FakeAnalyst(GOOD_ANALYSIS)
    callbacks, pending, _messages, stored = await _spread_action(sessions, analyst)
    spread_message = SimpleNamespace(
        message_id=777,
        chat=SimpleNamespace(id=GROUP, is_forum=False),
        message_thread_id=None,
        is_topic_message=False,
        reply=AsyncMock(return_value=SimpleNamespace(message_id=902)),
    )
    query = SimpleNamespace(
        data=f"cb:{stored.id}:a",
        from_user=SimpleNamespace(id=8, language_code="uk"),
        message=spread_message,
        answer=AsyncMock(),
    )
    await handle_callback(query, bot=AsyncMock(), callbacks=callbacks, bot_identity=BotIdentity(id=1, username="y"))
    spread_message.reply.assert_awaited_once()
    body = spread_message.reply.await_args.args[0]
    assert "Туз Кубків" in body and "<" not in body.replace("<b>", "").replace("</b>", "")
    assert (await pending.get(stored.id)).payload["analysis"] == GOOD_ANALYSIS
    query.answer.reset_mock()
    await handle_callback(query, bot=AsyncMock(), callbacks=callbacks, bot_identity=BotIdentity(id=1, username="y"))
    query.answer.assert_awaited_once_with(uk.TAROT_ANALYSIS_DONE, show_alert=False)
    spread_message.reply.assert_awaited_once()
    assert analyst.calls == 1


def test_guard_accepts_case_endings_and_rejects_foreign_titles() -> None:
    reading = _reader().analysis_input(LIVE_DEAL, language="uk", question=tarot_question(LIVE_ASK))
    guard = TarotAnalysisGuard(FULL_DECK)
    assert guard.accepts(GOOD_ANALYSIS, reading)
    inflected = "Тузом Кубків усе почалося, Королеву Пентаклів хитає, а Лицаря Жезлів несе вперед."
    assert guard.accepts(inflected, reading)
    assert guard.accepts(GOOD_ANALYSIS + " У світі зараз багато сили.", reading)
    assert not guard.accepts(GOOD_ANALYSIS + " Король Пентаклів теж поруч.", reading)
    assert not guard.accepts(GOOD_ANALYSIS + " Like The Tower.", reading)


@pytest.mark.parametrize("language", ["uk", "en"])
def test_guard_cuts_a_restated_template_back_to_the_card_reading_for_any_deal(language: str) -> None:
    reader = _reader()
    guard = TarotAnalysisGuard(FULL_DECK)
    question = tarot_question("розклади таро що чекає мене на роботі")
    for index in range(300):
        dealt = deal_from_seed(f"guard-{index}", KEYS, count=3)
        reading = reader.analysis_input(
            dealt, language=language, question=question if index % 2 else None
        )
        text = " ".join(f"{card.position} — {card.title}: {card.meaning}" for card in reading.cards)
        cleaned = guard.clean(f"{text} {reading.together} {reading.answer}", reading)
        assert cleaned is not None, dealt
        assert cleaned.startswith(text), dealt
        rest = cleaned[len(text):]
        assert "→" not in cleaned and reading.step not in rest, dealt
        assert reading.together.partition(":")[2].strip() not in rest, dealt


# --- No model on deal ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_dealing_never_calls_the_analysis_agent_or_the_reply_model(sessions, bot) -> None:  # noqa: F811
    analyst = _FakeAnalyst(GOOD_ANALYSIS)
    dp, tarot, _callbacks, _pending, _messages_repo, reply, intent = await _wire_spread_bot(
        sessions, analyst
    )
    try:
        phrase_photos, _ = await _feed(
            dp, bot, _message(text=LIVE_ASK, chat_id=GROUP, chat_type="supergroup", language_code="uk")
        )
    finally:
        messages.router._parent_router = None
    assert len(phrase_photos) == 1
    commands.router._parent_router = None
    command_dp = Dispatcher()
    command_dp["bot_identity"] = BotIdentity(id=106101106, username="mvsyukobot")
    command_dp["commands"] = SimpleNamespace(language_for=AsyncMock(return_value="uk"))
    command_dp["tarot_spread"] = tarot
    command_dp["turns"] = dp["turns"]
    command_dp["stickers"] = StickerCatalog.load()
    command_dp["sticker_cooldown"] = StickerCooldown()
    command_dp["memory"] = None
    command_dp["privacy"] = None
    command_dp.include_router(commands.router)
    try:
        taro_photos, _ = await _feed(
            command_dp, bot, _message(text="/taro", chat_id=GROUP, chat_type="supergroup", language_code="uk")
        )
    finally:
        commands.router._parent_router = None
    assert len(taro_photos) == 1
    assert analyst.calls == 0
    assert reply.calls == 0 and intent.calls == 0
