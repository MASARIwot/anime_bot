"""Tarot readings: slot lines, question answers, reversed lines, card of the day,
group repeats, follow-up history (#115), and the phrase match (#118).

Live check after deploy 66b1027: «Юко розкинь таро що очікувати наступного
тижня в Україні» dealt Вісімка Мечів (перевернута) → Вісімка Пентаклів →
Місяць (перевернута). The Past line read «Минуле ще тримає ще тіснішу пастку»
and nothing answered the question.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest

from tests.yuko.helpers import build_turns, stepping_clock, turn
from tests.yuko.fakes import FakeIntent, FakeReply
from yuko.data.tarot import FULL_DECK
from yuko.data.tarot_reading import SPREAD_CUES
from yuko.data.tarot_reversed import REVERSED_MEANINGS
from yuko.domain.tarot import (
    GROUP_REPEAT_WINDOW,
    DealtCard,
    TarotQuestion,
    deal_from_seed,
    parse_tarot_spread_ask,
    tarot_question,
)
from yuko.domain.turn import ReplyDraft, TurnRequest
from yuko.i18n import en, uk
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.gate import decide
from yuko.services.tarot import TarotSpreadService

LIVE_ASK = "Юко розкинь таро що очікувати наступного тижня в Україні"
LIVE_QUESTION = "що очікувати наступного тижня в Україні"
LIVE_DEAL = (
    DealtCard(key="swords-08", reversed=True),
    DealtCard(key="pentacles-08", reversed=False),
    DealtCard(key="18", reversed=True),
)
GROUP = -1001393208724
KEYS = tuple(card.key for card in FULL_DECK)
CARDS = {card.key: card for card in FULL_DECK}
_WORD = re.compile(r"[\w'’ʼ-]+")


def _doubled_word(text: str) -> str | None:
    """A word said twice in a row inside one sentence or clause («ще ще»)."""
    for part in re.split(r"[.!?:;\n—]", re.sub(r"<[^>]+>", " ", text)):
        words = [word.lower() for word in _WORD.findall(part)]
        for left, right in zip(words, words[1:]):
            if left == right:
                return left
    return None


def _slot_line(caption: str) -> str:
    return next(line for line in caption.split("\n") if line.startswith("<i>"))


class _FixedClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


# --- 1. Slot lines never double a word -------------------------------------------------


def test_live_spread_past_line_has_one_ще() -> None:
    service = TarotSpreadService()
    view = service.view_for_dealt(LIVE_DEAL, language="uk", page=0)
    assert view is not None
    line = _slot_line(view.message.text)
    assert line == "<i>Минуле тримає ще тіснішу пастку.</i>"
    assert "ще ще" not in view.message.text


@pytest.mark.parametrize("language", ["uk", "en"])
def test_no_slot_line_doubles_a_word_for_any_card_side_or_slot(language: str) -> None:
    service = TarotSpreadService()
    filler = DealtCard(key="00", reversed=False)
    for key in KEYS:
        for flipped in (False, True):
            hit = DealtCard(key=key, reversed=flipped)
            for page in range(3):
                dealt = [filler, filler, filler]
                dealt[page] = hit
                view = service.view_for_dealt(tuple(dealt), language=language, page=page)
                assert view is not None
                line = _slot_line(view.message.text)
                assert _doubled_word(line) is None, (key, flipped, page, line)


def test_no_caption_doubles_a_word_across_many_spreads() -> None:
    service = TarotSpreadService()
    question = TarotQuestion(text=LIVE_QUESTION, yes_no=False)
    for index in range(300):
        dealt = deal_from_seed(f"double-{index}", KEYS, count=3)
        for language in ("uk", "en"):
            for page in range(3):
                view = service.view_for_dealt(
                    dealt, language=language, page=page, question=question
                )
                assert view is not None
                assert _doubled_word(view.message.text) is None, (dealt, page)


# --- 2. A question gets one short answer -----------------------------------------------


def test_live_ask_is_read_as_an_open_question() -> None:
    assert tarot_question(LIVE_ASK) == TarotQuestion(text=LIVE_QUESTION, yes_no=False)


def test_live_spread_answers_the_question_on_every_page() -> None:
    service = TarotSpreadService()
    question = tarot_question(LIVE_ASK)
    expected = (
        f"<b>Відповідь</b> на «{LIVE_QUESTION}»: ясності поки не буде. "
        "Карти показують позаду ще тіснішу пастку, зараз — щоденне ремесло, "
        "далі — густіший туман, тож головне — не йти за привидом."
    )
    for page in range(3):
        view = service.view_for_dealt(LIVE_DEAL, language="uk", page=page, question=question)
        assert view is not None
        lines = view.message.text.split("\n")
        assert lines[-2:] == [expected, "Це настрій карт, а не прогноз подій."]
        assert sum(1 for line in lines if "Відповідь" in line) == 1
        assert len(view.message.text) < 1024


@pytest.mark.parametrize(
    ("text", "question"),
    [
        ("поворожи на таро, чи здам я іспит?", TarotQuestion("чи здам я іспит", True)),
        ("розклад таро: я здам іспит?", TarotQuestion("я здам іспит", True)),
        ("Юко, кинь таро, коли він напише", TarotQuestion("коли він напише", False)),
        ("розклади таро, будь ласка, що мене чекає завтра", TarotQuestion("що мене чекає завтра", False)),
        ("/taro чи вийде угода?", TarotQuestion("чи вийде угода", True)),
        ("tarot spread, will I pass the exam?", TarotQuestion("will I pass the exam", True)),
        ("do a tarot reading: what should I focus on", TarotQuestion("what should I focus on", False)),
    ],
)
def test_question_is_cut_out_of_the_ask(text: str, question: TarotQuestion) -> None:
    assert parse_tarot_spread_ask(text) is not None
    assert tarot_question(text) == question


@pytest.mark.parametrize(
    "text",
    ["Юко розкидай таро", "кинь таро", "таро на сьогодні", "Розклади карти таро", "/taro", "draw a card"],
)
def test_plain_deal_has_no_answer_line(text: str) -> None:
    service = TarotSpreadService()
    view = service.view_for(turn(text=text, chat_type="private", chat_id=7), language="uk")
    assert view is not None
    assert tarot_question(text) is None
    assert "Відповідь" not in view.message.text


def test_yes_no_answer_follows_the_cards() -> None:
    service = TarotSpreadService()
    question = TarotQuestion(text="чи здам я іспит", yes_no=True)
    hopeful = tuple(DealtCard(key=key, reversed=False) for key in ("19", "17", "21"))
    dimmed = tuple(DealtCard(key=key, reversed=True) for key in ("19", "17", "21"))
    mixed = (
        DealtCard(key="19", reversed=True),
        DealtCard(key="17", reversed=True),
        DealtCard(key="21", reversed=False),
    )
    fog = tuple(DealtCard(key=key, reversed=False) for key in ("18", "swords-08", "swords-09"))
    assert ": так. " in service.answer_for(hopeful, question, language="uk")
    assert ": можливо, але не одразу. " in service.answer_for(dimmed, question, language="uk")
    assert ": можливо, але не одразу. " in service.answer_for(mixed, question, language="uk")
    assert ": радше ні. " in service.answer_for(fog, question, language="uk")
    assert ": yes. " in service.answer_for(hopeful, question, language="en")


def test_reply_spread_answers_the_replied_question() -> None:
    service = TarotSpreadService()
    request = turn(
        text="Юко, розклад таро",
        reply_text="чи поїдемо ми влітку на море?",
        reply_to_message_id=55,
        reply_to_user_id=8,
    )
    assert service.question_for(request) == TarotQuestion(
        text="чи поїдемо ми влітку на море", yes_no=True
    )


# #165: a reply to Yuko's own probability answer quoted that answer, cut at 80 chars.
LIVE_BOT_REPLY = (
    "Як сценарну оцінку, не як реальну розвідку чи прогноз: приблизно 50% — затяжна "
    "війна на виснаження, 30% — заморожування, 20% — інше."
)
LIVE_REPLY_ASK = "Нє, розкинь таро і дай аналіз вірогідностей"


def _reply_to_yuko(text: str) -> TurnRequest:
    return turn(
        text=text,
        reply_text=LIVE_BOT_REPLY,
        reply_to_message_id=55,
        reply_to_user_id=99,
        chat_type="private",
        chat_id=7,
    )


def test_reply_to_yuko_does_not_quote_her_earlier_answer() -> None:
    service = TarotSpreadService()
    request = _reply_to_yuko(LIVE_REPLY_ASK)
    assert service.question_for(request) is None
    view = service.view_for(request, language="uk")
    assert view is not None
    assert "Як сценарну" not in view.message.text
    assert "Відповідь" not in view.message.text


def test_reply_to_yuko_quotes_the_current_ask() -> None:
    service = TarotSpreadService()
    request = _reply_to_yuko("розкинь таро, що чекає мене завтра?")
    assert service.question_for(request) == TarotQuestion(text="що чекає мене завтра", yes_no=False)
    view = service.view_for(request, language="uk")
    assert view is not None
    assert "на «що чекає мене завтра»:" in view.message.text
    assert "Як сценарну" not in view.message.text


# --- 3a. Reversed cards get a real reversed line ---------------------------------------


def test_every_card_has_its_own_reversed_meaning() -> None:
    assert set(REVERSED_MEANINGS) == set(KEYS)
    for key, meaning in REVERSED_MEANINGS.items():
        assert meaning.uk.strip() and meaning.en.strip(), key
        assert meaning.uk != CARDS[key].blurb_uk, key
        assert meaning.en != CARDS[key].blurb_en, key
    assert len({meaning.uk for meaning in REVERSED_MEANINGS.values()}) == len(KEYS)


def test_reversed_caption_shows_the_reversed_meaning_not_a_generic_prefix() -> None:
    service = TarotSpreadService()
    view = service.view_for_dealt(LIVE_DEAL, language="uk", page=0)
    assert view is not None
    lines = view.message.text.split("\n")
    assert lines[0] == "<b>Минуле — Вісімка Мечів · перевернута</b>"
    assert lines[1] == REVERSED_MEANINGS["swords-08"].uk
    assert "слабше або навпаки" not in view.message.text
    assert CARDS["swords-08"].blurb_uk.rstrip(".") not in view.message.text
    upright = service.view_for_dealt(LIVE_DEAL, language="uk", page=1)
    assert upright is not None
    assert upright.message.text.split("\n")[1] == CARDS["pentacles-08"].blurb_uk


# --- 3b. Card of the day ---------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["Юко, карта дня", "витягни карту дня", "card of the day", "/taro day", "/taro@mvsyukobot дня"],
)
def test_card_of_the_day_is_a_one_card_daily_ask(text: str) -> None:
    ask = parse_tarot_spread_ask(text)
    assert ask is not None and ask.daily and ask.count == 1


def test_card_of_the_day_is_stable_per_person_per_kyiv_day() -> None:
    clock = _FixedClock(datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc))
    service = TarotSpreadService(clock=clock)
    ask = parse_tarot_spread_ask("Юко, карта дня")
    assert ask is not None
    morning = service.deal_for_request(
        turn(text="Юко, карта дня", telegram_message_id=1, chat_id=GROUP), ask
    )
    clock.now = datetime(2026, 12, 22, 21, 30, tzinfo=timezone.utc)
    evening = service.deal_for_request(
        turn(text="карта дня?", telegram_message_id=900, chat_id=7, chat_type="private"), ask
    )
    assert morning == evening and len(morning) == 1
    others = {
        service.deal_for_request(turn(text="карта дня", user_id=user_id), ask)
        for user_id in range(100, 120)
    }
    assert len(others) > 1
    # 22:30 UTC is already the 23rd in Kyiv.
    clock.now = datetime(2026, 12, 22, 22, 30, tzinfo=timezone.utc)
    days = {
        service.deal_for_request(turn(text="карта дня", user_id=user_id), ask)
        for user_id in range(100, 120)
    }
    assert days != others


def test_card_of_the_day_caption_names_the_slot() -> None:
    service = TarotSpreadService()
    view = service.view_for(turn(text="Юко, карта дня"), language="uk")
    assert view is not None
    assert view.message.text.startswith("<b>Карта дня — ")
    assert "Ця карта" not in view.message.text
    assert "наступний крок" not in view.message.text
    assert view.history_text.startswith("Карта дня:")


# --- 3c. A group repeat within a couple of minutes gets a short line --------------------


@pytest.mark.asyncio
async def test_group_repeat_gets_a_short_line_instead_of_a_photo() -> None:
    clock = _FixedClock(datetime(2026, 12, 22, 20, 0, tzinfo=timezone.utc))
    service = TarotSpreadService(clock=clock)
    first = await service.open_view(turn(text=LIVE_ASK, chat_id=GROUP, telegram_message_id=1), language="uk")
    assert first is not None and first.message.photo_path and not first.repeat
    clock.now += timedelta(seconds=40)
    again = await service.open_view(turn(text="кинь таро", chat_id=GROUP, telegram_message_id=2), language="uk")
    assert again is not None and again.repeat
    assert again.message.photo_path is None
    assert again.message.text == uk.TAROT_GROUP_REPEAT
    other = await service.open_view(
        turn(text="кинь таро", chat_id=GROUP, user_id=8, telegram_message_id=3), language="uk"
    )
    assert other is not None and other.message.photo_path and not other.repeat
    clock.now += GROUP_REPEAT_WINDOW
    later = await service.open_view(turn(text="кинь таро", chat_id=GROUP, telegram_message_id=4), language="uk")
    assert later is not None and later.message.photo_path and not later.repeat


@pytest.mark.asyncio
async def test_private_repeat_and_daily_repeat_lines() -> None:
    clock = _FixedClock(datetime(2026, 12, 22, 20, 0, tzinfo=timezone.utc))
    service = TarotSpreadService(clock=clock)
    for message_id in (1, 2):
        view = await service.open_view(
            turn(text="кинь таро", chat_id=7, chat_type="private", telegram_message_id=message_id),
            language="uk",
        )
        assert view is not None and view.message.photo_path
    await service.open_view(turn(text="карта дня", chat_id=GROUP, telegram_message_id=5), language="en")
    daily = await service.open_view(turn(text="card of the day", chat_id=GROUP, telegram_message_id=6), language="en")
    assert daily is not None and daily.repeat
    assert daily.message.text == en.TAROT_DAILY_REPEAT


# --- 3d. All three cards are kept for follow-ups ---------------------------------------


def test_history_keeps_every_card_side_meaning_and_answer() -> None:
    service = TarotSpreadService()
    view = service.view_for_dealt(
        LIVE_DEAL, language="uk", page=0, question=tarot_question(LIVE_ASK)
    )
    assert view is not None
    assert view.history_text.split("\n") == [
        f"Розклад таро «{LIVE_QUESTION}»:",
        f"Минуле — Вісімка Мечів (перевернута): {REVERSED_MEANINGS['swords-08'].uk}",
        f"Зараз — Вісімка Пентаклів: {CARDS['pentacles-08'].blurb_uk}",
        f"Далі — Місяць (перевернута): {REVERSED_MEANINGS['18'].uk}",
        "Разом: Вісімка Мечів → Вісімка Пентаклів → Місяць. Лад зараз — лише перепочинок: "
        "туман з минулого повертається далі. Дві карти перевернуті: справі треба дозріти, "
        "без поспіху.",
        f"Відповідь на «{LIVE_QUESTION}»: ясності поки не буде. Карти показують позаду "
        "ще тіснішу пастку, зараз — щоденне ремесло, далі — густіший туман, тож головне — "
        "не йти за привидом.",
        "Це настрій карт, а не прогноз подій.",
    ]
    assert "<" not in view.history_text


async def _wired(sessions):
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    pending = PostgresPendingActionRepository(sessions)
    turns, reply, intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent("none"),
        reply=FakeReply(ReplyDraft(text="MODEL_REPLY", language="uk")),
    )
    turns._tarot_spread = TarotSpreadService(pending=pending, clock=stepping_clock())
    return turns, reply, intent, pending


@pytest.mark.asyncio
async def test_live_ask_end_to_end_deals_answers_and_stores_all_cards(sessions) -> None:
    turns, reply, intent, pending = await _wired(sessions)
    result = await turns.handle(
        turn(text=LIVE_ASK, chat_id=GROUP, chat_type="supergroup", telegram_message_id=7001)
    )
    assert "tarot_spread" in result.steps
    assert reply.calls == 0 and intent.calls == 0
    caption = result.messages[0].text
    assert result.messages[0].photo_path
    assert "ще ще" not in caption
    assert f"<b>Відповідь</b> на «{LIVE_QUESTION}»: " in caption
    assert result.tarot_prompt is not None
    stored = await pending.get(result.tarot_prompt.action_id)
    assert stored is not None
    assert stored.payload["question"] == {"text": LIVE_QUESTION, "yes_no": False}
    history = await PostgresMessageRepository(sessions).recent_in_thread(GROUP, 0)
    spread = [row.content for row in history if row.role == "assistant"]
    assert len(spread) == 1
    titles = [CARDS[item["key"]].title_uk for item in stored.payload["cards"]]
    for position, title in zip(("Минуле", "Зараз", "Далі"), titles):
        assert f"{position} — {title}" in spread[0]
    assert f"Відповідь на «{LIVE_QUESTION}»" in spread[0]


@pytest.mark.asyncio
async def test_pager_flip_keeps_the_answer(sessions) -> None:
    turns, _reply, _intent, pending = await _wired(sessions)
    tarot = turns._tarot_spread
    view = await tarot.open_view(
        turn(text=LIVE_ASK, chat_id=GROUP, telegram_message_id=7002),
        language="uk",
        chat_id=GROUP,
    )
    assert view is not None and view.prompt is not None
    await tarot.bind(view.prompt.action_id, 9100)
    stored = await pending.get(view.prompt.action_id)
    assert stored is not None
    outcome = await tarot.flip(
        stored.payload,
        "p2",
        action_id=stored.id,
        language="uk",
        message_id=9100,
        prompt_message_id=9100,
    )
    assert outcome.photo_caption is not None
    assert outcome.photo_caption.startswith("<b>Далі — ")
    assert f"<b>Відповідь</b> на «{LIVE_QUESTION}»: " in outcome.photo_caption


# --- 4. Request words sit next to «таро» (#118) ----------------------------------------


NOT_A_DEAL = (
    "таро це фігня, давай краще кави",
    "таро це фігня давай краще кави",
    "Юко, таро це фігня, давай краще кави",
    "не люблю таро, кинь мені краще мем",
    "таро — повна дурня, зроби мені какао",
    "кинь каву, таро потім",
    "хочу кави, а не таро",
    "я хочу знати історію таро",
    "що таке розклад таро",
    "чому таро таке популярне",
)

STILL_DEALS = (
    LIVE_ASK,
    "Юко, кинь мені, будь ласка, таро",
    "дай мені одну карту таро",
    "погадай мені на картах таро",
    "Юко зроби мені таро",
    "таро на тиждень",
    "tarot for today",
    "do a tarot reading",
    "розклади таро що означає цей сон",
)


@pytest.mark.parametrize("text", NOT_A_DEAL)
def test_request_word_away_from_tarot_does_not_deal(text: str) -> None:
    assert parse_tarot_spread_ask(text) is None
    decision = decide(turn(text=text.replace("Юко, ", ""), chat_id=GROUP, chat_type="supergroup"))
    assert decision.reason != "tarot"


@pytest.mark.parametrize("text", STILL_DEALS)
def test_request_word_next_to_tarot_still_deals(text: str) -> None:
    assert parse_tarot_spread_ask(text) is not None


def test_coffee_line_named_to_yuko_goes_to_chat_not_cards() -> None:
    request = turn(text="Юко, таро це фігня, давай краще кави", chat_id=GROUP)
    decision = decide(request)
    assert decision.should_reply and decision.reason == "name"
    assert parse_tarot_spread_ask(request.text) is None


def test_every_spread_cue_still_has_cue_data() -> None:
    assert set(SPREAD_CUES) == set(KEYS)
