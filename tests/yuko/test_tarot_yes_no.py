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
from yuko.services.tarot_guard import (
    TarotCardMentions,
    caption_yes_no_verdict,
    contradicts_caption_verdict,
)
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
    assert yes_no_polarity("чи запуститься програма") is YesNoPolarity.NEUTRAL
    assert yes_no_polarity("чи він програміст") is YesNoPolarity.NEUTRAL
    assert yes_no_polarity("чи вивчатиме програмування") is YesNoPolarity.NEUTRAL
    assert yes_no_polarity("чи він програє") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("чи буде програш") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("чи вона програла") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("чи команда програє матч") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("чи може він програти") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("чи буде програвати") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("чи він програватиме") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("чи програватимуть") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("чи матч буде програним") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("чи не буде провалу") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("чи не матиме успіху") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("чи не він провалиться") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("чи не буде в нього провалу") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("чи не матиме він успіху") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("won't he fail") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("без сумніву чи він провалиться") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("чи не запізниться і чи провалиться") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("без провалу") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("without a failure") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("чи без нього буде провал") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("without her will they fail") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("чи без нього провалиться") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("чи без нього може провалитися") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("without her they fail") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("without her failing") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("without her failure") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("without being a failure") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("без її провалу") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("чи буде без її провалу") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("без її успіху") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("без її виграшу") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("without her win") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("without her wins") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("without her flop") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("without her flops") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("without her they win") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("чи без нього виграє") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("чи без нього виграватиме") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("чи без нього вдалося") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("чи без нього вдали") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("чи без нього провалить") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("чи без нього провалюватиме") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("без її провального") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("без її вдалішого") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("без її успішного") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("уникнути провалу") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("no failure") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("avoid failure") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("won't fail") is YesNoPolarity.FAVORABLE
    assert yes_no_polarity("чи буде невдалим") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("will it be unsuccessful") is YesNoPolarity.UNFAVORABLE
    assert yes_no_polarity("will it be a loss") is YesNoPolarity.UNFAVORABLE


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


def test_program_ask_is_not_treated_as_a_loss() -> None:
    service = TarotSpreadService()
    question = TarotQuestion(text="чи запуститься програма", yes_no=True)
    answer = plain_text(service.answer_for(POTTER_DEAL, question, language="uk"))
    lost = plain_text(
        service.answer_for(
            POTTER_DEAL,
            TarotQuestion(text="чи він програє", yes_no=True),
            language="uk",
        )
    )
    assert _verdict(answer) != "радше ні"
    assert _verdict(lost) == "радше ні"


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


def test_caption_verdict_survives_a_colon_in_the_question() -> None:
    answer = "Відповідь на «чи буде так: успіх»: так. Карти показують тепло."
    assert caption_yes_no_verdict(answer) == "так"
    assert contradicts_caption_verdict("Радше ні, успіху не буде.", answer)


def test_kept_rather_no_is_not_rejected_for_discourse_tak() -> None:
    caption = "Відповідь на «чи він провалиться чи ні»: радше ні. Карти показують турботу."
    kept = (
        "Минуле — Двійка Мечів. Зараз — Королева Кубків. Далі — Лицар Кубків. "
        "Відповідь не так проста, але радше ні. Так, пауза лишається позаду."
    )
    assert not contradicts_caption_verdict(kept, caption)
    assert not contradicts_caption_verdict(
        "The answer is not yes. The cards keep a pause and care.",
        "Answer to “will it fail”: rather no. The cards show care.",
    )
    reversed_yes = "Відповідь: так. Серіал вийде сильним."
    assert contradicts_caption_verdict(reversed_yes, caption)
    reversed_comma = "Відповідь: так, серіал вийде сильним."
    assert contradicts_caption_verdict(reversed_comma, caption)


def test_maybe_caption_rejects_a_later_hard_yes_or_no() -> None:
    caption = (
        "Відповідь на «чи здам я іспит»: можливо, але не одразу. "
        "Карти показують паузу."
    )
    assert contradicts_caption_verdict("Відповідь: так. Іспит складу.", caption)
    assert contradicts_caption_verdict("Радше ні, іспит не складу.", caption)
    kept = "Можливо, але не одразу: карти просять не поспішати з висновком."
    assert not contradicts_caption_verdict(kept, caption)
    hedged = "Відповідь: так, можливо, але не одразу. Карти просять не поспішати."
    assert not contradicts_caption_verdict(hedged, caption)
    english_caption = (
        "Answer to “will I pass the exam”: maybe, but not right away. "
        "The cards show a pause."
    )
    english_hedged = (
        "Answer: yes, maybe, but not right away. The cards ask not to rush."
    )
    assert not contradicts_caption_verdict(english_hedged, english_caption)


def test_reliability_hedge_keeps_the_caption_verdict() -> None:
    caption = "Відповідь на «чи він провалиться чи ні»: радше ні. Карти показують турботу."
    hedged = (
        "Радше ні щодо провалу. Карти не дають надійної відповіді щодо точної дати."
    )
    assert not contradicts_caption_verdict(hedged, caption)
    assert contradicts_caption_verdict(LIVE_REFUSAL, caption)
    english_caption = "Answer to “will it fail”: rather no. The cards show care."
    assert contradicts_caption_verdict(
        "The cards cannot give a reliable yes or no.",
        english_caption,
    )
    assert contradicts_caption_verdict(
        "They can't offer a reliable yes or no.",
        english_caption,
    )
    assert not contradicts_caption_verdict(
        "Rather no. The cards cannot give a reliable date.",
        english_caption,
    )
    assert contradicts_caption_verdict(
        'The cards cannot give a reliable "yes" or "no".',
        english_caption,
    )
    assert contradicts_caption_verdict(
        "They can’t offer a reliable yes or no.",
        english_caption,
    )
    assert contradicts_caption_verdict(
        "They canʼt offer a reliable yes or no.",
        english_caption,
    )
    assert contradicts_caption_verdict(
        "No reliable “yes” or “no”.",
        english_caption,
    )
