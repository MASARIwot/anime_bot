"""«Аналіз Юко» never repeats the template reading already on the spread (#158).

Live sample, 23 Dec 2026: Вісімка Пентаклів → Вісімка Кубків → Четвірка
Пентаклів (перевернута), no question. The spread caption showed «Разом:» with
the card chain, «Лад і зміна тягнуть у різні боки» and «Наступний крок: не
тримати все при собі». The analysis reply then read every card and said the
same contrast and the same next step again.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from tests.yuko.fakes import FakeSensitivity
from yuko.agents.tarot_analysis import analysis_prompt
from yuko.data.tarot import FULL_DECK
from yuko.domain.tarot import TAROT_SPREAD_KIND, DealtCard
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.callbacks import CallbackService
from yuko.services.memory import MemoryService
from yuko.services.privacy import PrivacyService
from yuko.services.tarot import TarotSpreadService
from yuko.services.tarot_analysis import TarotAnalysisGuard, TarotAnalysisService
from yuko.services.tarot_guard import TarotCardMentions
from yuko.services.tarot_reader import TarotReader

GROUP = -1001393208724
CARDS = {card.key: card for card in FULL_DECK}
LIVE_DEAL = (
    DealtCard(key="pentacles-08", reversed=False),
    DealtCard(key="cups-08", reversed=False),
    DealtCard(key="pentacles-04", reversed=True),
)
CARD_LINES = (
    "Минуле — Вісімка Пентаклів: увага до деталей і щоденна праця допомагали підтримувати лад "
    "у матеріальному й домашньому. "
    "Зараз — Вісімка Кубків: це карта-вісь: почуття підказують відійти від того, що вже не наповнює. "
    "Далі — Четвірка Пентаклів (перевернута): хватка за своє може міцнішати, але її сила поки "
    "слабша й повернена всередину."
)
REPEATED_CONTRAST = (
    "Разом практичний лад і емоційна зміна тягнуть у різні боки, а далі проявляється обережність "
    "щодо того, що належить зберегти."
)
REPEATED_STEP = (
    "Наступний крок — не тримати все при собі й залишити трохи простору для відпускання."
)
LIVE_ANALYSIS = f"{CARD_LINES} {REPEATED_CONTRAST} {REPEATED_STEP}"


def _reading(language: str = "uk"):
    return TarotReader(CARDS).analysis_input(LIVE_DEAL, language=language, question=None)


class _Analyst:
    def __init__(self, reply: str) -> None:
        self._reply = reply
        self.calls = 0

    async def analyze(self, reading) -> str:
        self.calls += 1
        return self._reply


async def _press_live_spread(sessions, reply: str):
    pending = PostgresPendingActionRepository(sessions)
    users = PostgresUserRepository(sessions)
    tarot = TarotSpreadService(pending=pending, analysis_enabled=True)
    analysis = TarotAnalysisService(
        _Analyst(reply),
        spreads=tarot,
        pending=pending,
        messages=PostgresMessageRepository(sessions),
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
    stored = await pending.add(
        kind=TAROT_SPREAD_KIND,
        chat_id=GROUP,
        owner_user_id=None,
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        payload={
            "language": "uk",
            "count": 3,
            "cards": [{"key": hit.key, "reversed": hit.reversed} for hit in LIVE_DEAL],
            "question": None,
        },
        prompt_message_id=777,
    )
    caption = tarot.view_for_dealt(LIVE_DEAL, language="uk", page=2).message.text
    outcome = await callbacks.handle(
        f"cb:{stored.id}:a", actor_id=8, chat_id=GROUP, message_id=777
    )
    return caption, outcome


@pytest.mark.asyncio
async def test_live_analysis_reply_reads_each_card_once_without_the_caption_reading(sessions) -> None:
    caption, outcome = await _press_live_spread(sessions, LIVE_ANALYSIS)
    assert "тягнуть у різні боки" in caption and "не тримати все при собі" in caption
    assert outcome.reply is not None
    text = outcome.reply.text
    assert text == CARD_LINES
    assert "тягнуть у різні боки" not in text
    assert "не тримати все при собі" not in text
    mentions = TarotCardMentions(FULL_DECK)
    keys = [hit.key for hit in LIVE_DEAL]
    for sentence, key in zip(text.split(". "), keys):
        assert mentions.named(sentence, keys) == (key,)


def test_guard_drops_the_repeated_contrast_and_step_but_keeps_every_card() -> None:
    guard = TarotAnalysisGuard(FULL_DECK)
    reading = _reading()
    assert guard.clean(LIVE_ANALYSIS, reading) == CARD_LINES
    assert guard.clean(f"{CARD_LINES} {reading.together}", reading) == CARD_LINES


def test_a_story_line_the_template_does_not_say_stays() -> None:
    story = "Вісімка Кубків тут — поворот: від праці заради порядку до пошуку того, що справді гріє."
    assert TarotAnalysisGuard(FULL_DECK).clean(f"{CARD_LINES} {story}", _reading()) == (
        f"{CARD_LINES} {story}"
    )


def test_the_first_sentence_that_reads_a_card_is_never_dropped() -> None:
    echo_card = "Далі — Четвірка Пентаклів лежить перевернутою картою: там сила поки слабша."
    reply = (
        "Минуле — Вісімка Пентаклів: праця тримала лад. "
        "Зараз — Вісімка Кубків: час відійти. "
        f"{echo_card}"
    )
    assert TarotAnalysisGuard(FULL_DECK).clean(reply, _reading()) == reply


def test_english_analysis_drops_the_repeated_contrast_and_step() -> None:
    reading = _reading("en")
    cards = (
        "Past — Eight of Pentacles: steady craft kept things in order. "
        "Now — Eight of Cups: feeling says walk away from what no longer fills you. "
        "Next — Four of Pentacles, reversed: the grip tightens but its force is weaker."
    )
    reply = (
        f"{cards} Together, order and change pull in different directions. "
        "Next step: stop keeping everything close."
    )
    assert TarotAnalysisGuard(FULL_DECK).clean(reply, reading) == cards


def test_a_reply_that_is_only_the_template_is_rejected() -> None:
    reading = _reading()
    assert TarotAnalysisGuard(FULL_DECK).clean(f"{REPEATED_CONTRAST} {REPEATED_STEP}", reading) is None


def test_prompt_marks_the_template_and_its_step_as_already_shown() -> None:
    reading = _reading()
    assert reading.step == "не тримати все при собі"
    prompt = analysis_prompt(reading)
    assert f"Template reading (already shown, do not repeat): {reading.together}" in prompt
    assert f"Template next step (already shown, do not repeat): {reading.step}" in prompt
