"""Spoken one-card and daily-card captions (#180).

A one-card caption is a short note to a person: the card's own meaning,
then one nudge from that card's own step. Catalog labels and motif leans
stay off that caption.
"""

from __future__ import annotations

import pytest

from tests.yuko.helpers import turn
from yuko.data.tarot import FULL_DECK
from yuko.data.tarot_reading import ANSWER_TONE_EN, ANSWER_TONE_UK, SPREAD_CUES
from yuko.data.tarot_spoken import SPOKEN_NOTES, spoken_note
from yuko.domain.tarot import DealtCard
from yuko.services.tarot import TarotSpreadService
from yuko.services.tarot_reader import plain_text

KEYS = tuple(card.key for card in FULL_DECK)
KING_OF_CUPS_REVERSED_UK = (
    "<b>Карта дня — Король Кубків · перевернута</b>\n"
    "Сьогодні спокій може стати холодним: тримаєш почуття рівно, а тепло вже не доходить. "
    "Не ховай серце за цей спокій — можна лишатися рівною і все ж показати, що тобі не байдуже."
)
KING_OF_CUPS_REVERSED_EN = (
    "<b>Card of the day — King of Cups · reversed</b>\n"
    "Today calm can turn cold: you hold feeling evenly, and the warmth no longer reaches. "
    "Don't hide the heart behind that calm — you can stay even and still show that you care."
)
_LABELS = (
    "Ця карта",
    "This card",
    "наступний крок",
    "Next step",
    "next step",
)


def test_every_card_has_a_spoken_note_on_both_sides() -> None:
    assert set(SPOKEN_NOTES) == set(KEYS)
    for key in KEYS:
        upright, reversed_note = SPOKEN_NOTES[key]
        for note in (upright, reversed_note):
            assert note.theme_uk.strip() and note.theme_en.strip(), key
            assert note.nudge_uk.strip() and note.nudge_en.strip(), key
            rendered_uk = note.render(english=False)
            rendered_en = note.render(english=True)
            for label in _LABELS:
                assert label not in rendered_uk
                assert label not in rendered_en
        assert upright.render(english=False) != reversed_note.render(english=False), key
        assert spoken_note(key, False) is upright
        assert spoken_note(key, True) is reversed_note


def test_king_of_cups_reversed_daily_caption_is_a_spoken_note() -> None:
    service = TarotSpreadService()
    dealt = (DealtCard(key="cups-14", reversed=True),)
    uk = service.view_for_dealt(dealt, language="uk", daily=True)
    en = service.view_for_dealt(dealt, language="en", daily=True)
    assert uk is not None and en is not None
    assert uk.message.text == KING_OF_CUPS_REVERSED_UK
    assert en.message.text == KING_OF_CUPS_REVERSED_EN
    assert "Ця карта" not in uk.message.text
    assert "порядок" not in uk.message.text
    assert ANSWER_TONE_UK["order"][1] not in uk.message.text
    assert ANSWER_TONE_EN["order"][1] not in en.message.text
    assert "Не ховай серце за цей спокій" in uk.message.text
    assert SPREAD_CUES["cups-14"].motif == "order"


@pytest.mark.parametrize("language", ["uk", "en"])
def test_daily_and_one_card_captions_drop_catalog_labels(language: str) -> None:
    service = TarotSpreadService()
    daily = service.view_for(turn(text="Юко, карта дня"), language=language)
    one = service.view_for(turn(text="витягни одну карту таро"), language=language)
    assert daily is not None and one is not None
    for view in (daily, one):
        text = view.message.text
        for label in _LABELS:
            assert label not in text
        assert len(text) < 1024
        body = plain_text(text).split("\n", 1)[1]
        assert body.strip()
        assert "Разом:" not in text
        assert "The spread:" not in text


@pytest.mark.parametrize("language", ["uk", "en"])
def test_every_one_card_caption_stays_under_the_telegram_limit(language: str) -> None:
    service = TarotSpreadService()
    for key in KEYS:
        for flipped in (False, True):
            view = service.view_for_dealt(
                (DealtCard(key=key, reversed=flipped),),
                language=language,
                daily=True,
            )
            assert view is not None
            assert len(view.message.text) < 1024, (key, flipped, language)
            for label in _LABELS:
                assert label not in view.message.text


def test_three_card_pages_keep_the_catalog_meaning_and_spread_summary() -> None:
    service = TarotSpreadService()
    dealt = (
        DealtCard(key="cups-14", reversed=True),
        DealtCard(key="19", reversed=False),
        DealtCard(key="pentacles-09", reversed=True),
    )
    view = service.view_for_dealt(dealt, language="uk", page=0)
    assert view is not None
    lines = view.message.text.split("\n")
    assert lines[0] == "<b>Минуле — Король Кубків · перевернута</b>"
    assert lines[1] == "Стриманість стає холодом."
    assert "<b>Разом:</b> " in view.message.text
    assert "Ця карта" not in view.message.text
