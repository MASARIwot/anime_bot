"""Yes/no answers follow card meanings and the question (#196).

Live ask: «Юко розкинь таро на серіал по Гаррі Поттеру, і чи він провалиться чи ні»
dealt Двійка Мечів → Королева Кубків → Лицар Кубків, all upright. The caption
answered «так» from an upright-card count, then a later reading said the cards
gave no reliable yes or no.
"""

from __future__ import annotations

from yuko.data.tarot import FULL_DECK
from yuko.domain.tarot import DealtCard, TarotQuestion, YesNoPolarity, tarot_question, yes_no_polarity
from yuko.services.tarot import TarotSpreadService
from yuko.services.tarot_analysis import TarotAnalysisGuard
from yuko.services.tarot_follow_up import TarotFollowUpCover
from yuko.services.tarot_guard import TarotCardMentions, contradicts_caption_verdict
from yuko.services.tarot_reader import TarotReader, plain_text

POTTER_ASK = "Юко розкинь таро на серіал по Гаррі Поттеру, і чи він провалиться чи ні"
POTTER_FAIL = TarotQuestion(text="чи він провалиться чи ні", yes_no=True)
POTTER_SUCCESS = TarotQuestion(text="чи він матиме успіх", yes_no=True)
POTTER_DEAL = (
    DealtCard(key="swords-02", reversed=False),
    DealtCard(key="cups-13", reversed=False),
    DealtCard(key="cups-12", reversed=False),
)
CARDS = {card.key: card for card in FULL_DECK}
LIVE_REFUSAL = (
    "Минуле — Двійка Мечів: нерішучість могла залишити ситуацію без руху. "
    "Зараз — Королева Кубків: емпатія допомагає зберігати спокій і чути почуття. "
    "Далі — Лицар Кубків: попереду радше м’який емоційний жест, але це напрям, не вирок. "
    "Разом це історія про те, як уважність до почуттів змінює тон ситуації. "
    "Карти не дають надійної відповіді «так» чи «ні» щодо того, чи він провалиться."
)


def _reader() -> TarotReader:
    return TarotReader(CARDS)


def _verdict(answer: str) -> str:
    lead, _, rest = answer.partition(": ")
    assert lead
    return rest.split(". ", 1)[0]


def test_live_potter_ask_is_a_failure_yes_no() -> None:
    assert tarot_question(POTTER_ASK) == POTTER_FAIL
    assert yes_no_polarity(POTTER_FAIL.text) is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity(POTTER_SUCCESS.text) is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("чи здам я іспит") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("will it fail") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("will it succeed") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("чи не провалиться") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("чи поїдемо ми влітку на море") is YesNoPolarity.NEUTRAL


def test_potter_failure_does_not_answer_tak_from_upright_cards() -> None:
    service = TarotSpreadService()
    answer = plain_text(service.answer_for(POTTER_DEAL, POTTER_FAIL, language="uk"))
    assert ": так. " not in f"{answer} "
    assert "патову паузу" in answer
    assert "спокійну турботу" in answer
    assert "запрошення серця" in answer
    assert _verdict(answer) == "радше ні"


def test_potter_success_and_failure_do_not_share_a_verdict() -> None:
    service = TarotSpreadService()
    failed = plain_text(service.answer_for(POTTER_DEAL, POTTER_FAIL, language="uk"))
    succeeded = plain_text(service.answer_for(POTTER_DEAL, POTTER_SUCCESS, language="uk"))
    assert _verdict(failed) != _verdict(succeeded)
    assert _verdict(succeeded) == "так"
    english_fail = plain_text(
        service.answer_for(
            POTTER_DEAL,
            TarotQuestion(text="will it fail", yes_no=True),
            language="en",
        )
    )
    english_success = plain_text(
        service.answer_for(
            POTTER_DEAL,
            TarotQuestion(text="will it succeed", yes_no=True),
            language="en",
        )
    )
    assert _verdict(english_fail) != _verdict(english_success)
    assert _verdict(english_fail) == "rather no"
    assert _verdict(english_success) == "yes"


def test_later_reading_cannot_refuse_the_caption_verdict() -> None:
    reader = _reader()
    reading = reader.analysis_input(POTTER_DEAL, language="uk", question=POTTER_FAIL)
    assert reading is not None
    assert "радше ні" in reading.answer
    assert contradicts_caption_verdict(LIVE_REFUSAL, reading.answer)
    guard = TarotAnalysisGuard(FULL_DECK)
    assert not guard.accepts(LIVE_REFUSAL, reading)
    kept = (
        "Минуле — Двійка Мечів: пауза ще тримає вибір закритим. "
        "Зараз — Королева Кубків: спокійна турбота поруч. "
        "Далі — Лицар Кубків: запрошення серця. "
        "Радше ні: карти не показують провалу, лише паузу і тепло."
    )
    assert guard.accepts(kept, reading)


def test_follow_up_cannot_refuse_the_caption_verdict() -> None:
    from yuko.domain.tarot import DealtSpread

    spread = DealtSpread(cards=POTTER_DEAL, question=POTTER_FAIL, language="uk")
    cover = TarotFollowUpCover(_reader(), TarotCardMentions(FULL_DECK))
    refused = cover.coverage(LIVE_REFUSAL, spread)
    assert refused.contradicts_verdict
    assert not refused.complete
    kept = cover.coverage(
        "Минуле — Двійка Мечів, Зараз — Королева Кубків, Далі — Лицар Кубків. "
        "Радше ні щодо провалу: карти тримають паузу і турботу.",
        spread,
    )
    assert kept.complete
