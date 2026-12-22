"""Each spread page shows one dealt card: photo, title, meaning and reading agree.

Live report (#130): paging a three-card spread looked like «only the picture
changes, the text stays the same». The shared «Разом:» block dominated every
caption and was one fixed sentence with only cue nouns swapped.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest

from tests.yuko.helpers import turn, stepping_clock
from yuko.data.tarot import FULL_DECK, TarotCard
from yuko.data.tarot_reading import MOTIF_EN, MOTIF_UK, SPREAD_CUES
from yuko.data.tarot_reversed import REVERSED_MEANINGS
from yuko.domain.tarot import DealtCard, deal_from_seed
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.callbacks import CallbackService
from yuko.services.memory import MemoryService
from yuko.services.privacy import PrivacyService
from yuko.services.tarot import TarotSpreadService
from tests.yuko.fakes import FakeSensitivity

KEYS = tuple(card.key for card in FULL_DECK)
CARDS: dict[str, TarotCard] = {card.key: card for card in FULL_DECK}
CHAT_ID = -1001393208724
POSITIONS_UK = ("Минуле", "Зараз", "Далі")
SUMMARY_UK = "<b>Разом:</b> "
SUMMARY_EN = "<b>The spread:</b> "


def _header(caption: str) -> str:
    return caption.split("\n", 1)[0]


def _before_summary(caption: str) -> str:
    return caption.split(SUMMARY_UK, 1)[0]


def _summary(caption: str, marker: str = SUMMARY_UK) -> str:
    return caption.split(marker, 1)[1]


def _meaning(hit: DealtCard) -> str:
    """The line a card shows for its side, without its first letter and full stop."""
    text = REVERSED_MEANINGS[hit.key].uk if hit.reversed else CARDS[hit.key].blurb_uk
    return text[1:].rstrip(".")


def _seeds(count: int) -> list[tuple[DealtCard, ...]]:
    return [deal_from_seed(f"binding-{index}", KEYS, count=3) for index in range(count)]


def test_every_page_photo_title_and_meaning_come_from_the_dealt_card() -> None:
    service = TarotSpreadService()
    for dealt in _seeds(150):
        for page, hit in enumerate(dealt):
            view = service.view_for_dealt(dealt, language="uk", page=page)
            assert view is not None and view.page is not None
            card = CARDS[hit.key]
            assert view.page.card.key == hit.key
            assert view.page.hit == hit
            assert Path(view.message.photo_path or "").name == card.image_file
            assert view.page.cache_key == f"tarot:{hit.key}"
            header = _header(view.message.text)
            assert header.startswith(f"<b>{POSITIONS_UK[page]} — {card.title_uk}")
            assert ("перевернута" in header) is hit.reversed
            assert _meaning(hit) in _before_summary(view.message.text)
            for other in dealt:
                if other.key != hit.key:
                    assert _meaning(other) not in view.message.text


def test_each_page_reads_its_own_card_in_its_position() -> None:
    service = TarotSpreadService()
    for dealt in _seeds(150):
        pages = [
            service.view_for_dealt(dealt, language="uk", page=page) for page in range(3)
        ]
        bodies = [_before_summary(view.message.text) for view in pages if view is not None]
        assert len(bodies) == 3
        for page, hit in enumerate(dealt):
            cue = SPREAD_CUES[hit.key]
            hold = cue.hold_rev_uk if hit.reversed else cue.hold_uk
            assert hold in bodies[page], (page, hit)
        assert len(set(bodies)) == 3


def test_summary_names_the_dealt_cards_in_order() -> None:
    service = TarotSpreadService()
    for dealt in _seeds(150):
        uk = service.synthesis_for(dealt, language="uk")
        en = service.synthesis_for(dealt, language="en")
        titles_uk = [CARDS[hit.key].title_uk for hit in dealt]
        titles_en = [CARDS[hit.key].title_en for hit in dealt]
        assert " → ".join(titles_uk) in uk
        assert " → ".join(titles_en) in en


def _skeleton(summary: str, dealt: tuple[DealtCard, ...], *, english: bool) -> str:
    """The summary with every card-derived fragment blanked out."""
    fragments: list[str] = []
    for hit in dealt:
        card = CARDS[hit.key]
        cue = SPREAD_CUES[hit.key]
        if english:
            fragments += [card.title_en, cue.hold_en, cue.hold_rev_en, cue.step_en, cue.step_rev_en]
        else:
            fragments += [card.title_uk, cue.hold_uk, cue.hold_rev_uk, cue.step_uk, cue.step_rev_uk]
    labels = MOTIF_EN if english else MOTIF_UK
    fragments += list(labels.values())
    fragments += [fragment[:1].upper() + fragment[1:] for fragment in fragments]
    for fragment in sorted(set(fragments), key=len, reverse=True):
        summary = summary.replace(fragment, "_")
    return re.sub(r"_+(?:\s*_+)*", "_", summary)


@pytest.mark.parametrize("language", ["uk", "en"])
def test_summary_is_not_one_fixed_sentence_with_swapped_nouns(language: str) -> None:
    service = TarotSpreadService()
    english = language == "en"
    shapes: Counter[str] = Counter()
    deals = _seeds(400)
    for dealt in deals:
        shapes[_skeleton(service.synthesis_for(dealt, language=language), dealt, english=english)] += 1
    assert len(shapes) >= 6, shapes
    _shape, most = shapes.most_common(1)[0]
    assert most / len(deals) < 0.5, shapes.most_common(3)


def test_reversed_cards_change_the_summary() -> None:
    service = TarotSpreadService()
    upright = (
        DealtCard(key="01", reversed=False),
        DealtCard(key="cups-01", reversed=False),
        DealtCard(key="pentacles-13", reversed=False),
    )
    flipped = (
        DealtCard(key="01", reversed=True),
        DealtCard(key="cups-01", reversed=True),
        DealtCard(key="pentacles-13", reversed=False),
    )
    assert service.synthesis_for(upright, language="uk") != service.synthesis_for(
        flipped, language="uk"
    )
    assert "перевернут" in service.synthesis_for(flipped, language="uk")


def test_live_report_spread_pages_stay_bound() -> None:
    """Маг → Туз Кубків → Королева Пентаклів, as in the 22:39 report."""
    service = TarotSpreadService()
    dealt = (
        DealtCard(key="01", reversed=False),
        DealtCard(key="cups-01", reversed=False),
        DealtCard(key="pentacles-13", reversed=False),
    )
    expected = (
        ("Минуле — Маг", "01-magician.jpg", "зібрані інструменти"),
        ("Зараз — Туз Кубків", "cups-01.jpg", SPREAD_CUES["cups-01"].hold_uk),
        ("Далі — Королева Пентаклів", "pentacles-13.jpg", "практичну турботу"),
    )
    summaries = set()
    for page, (header, image, reading) in enumerate(expected):
        view = service.view_for_dealt(dealt, language="uk", page=page)
        assert view is not None
        assert _header(view.message.text) == f"<b>{header}</b>"
        assert Path(view.message.photo_path or "").name == image
        assert reading in _before_summary(view.message.text)
        summaries.add(_summary(view.message.text))
        assert len(view.message.text) < 1024
    assert len(summaries) == 1
    assert "Маг → Туз Кубків → Королева Пентаклів" in summaries.pop()


async def _wire(sessions):
    pending = PostgresPendingActionRepository(sessions)
    users = PostgresUserRepository(sessions)
    tarot = TarotSpreadService(pending=pending, clock=stepping_clock())
    callbacks = CallbackService(
        pending,
        MemoryService(PostgresFactRepository(sessions), pending, FakeSensitivity()),
        PrivacyService(users),
        users,
        tarot_spread=tarot,
    )
    return pending, tarot, callbacks


@pytest.mark.asyncio
async def test_every_pager_button_swaps_photo_caption_and_cache_key_together(sessions) -> None:
    pending, tarot, callbacks = await _wire(sessions)
    view = await tarot.open_view(
        turn(text="/taro@mvsyukobot", chat_id=CHAT_ID, telegram_message_id=4001),
        language="uk",
        chat_id=CHAT_ID,
    )
    assert view is not None and view.prompt is not None and view.screen is not None
    await tarot.bind(view.prompt.action_id, 9001)
    stored = await pending.get(view.prompt.action_id)
    assert stored is not None
    dealt = tuple(
        DealtCard(key=item["key"], reversed=bool(item["reversed"]))
        for item in stored.payload["cards"]
    )
    screen = view.screen
    seen_photos: set[str] = set()
    # nav: prev/next; places: Минуле / Зараз / Далі
    for row, column, expected_page in ((0, 1, 1), (0, 1, 2), (0, 1, 0), (0, 0, 2), (1, 1, 1), (1, 0, 0)):
        button = screen.rows[row][column]
        outcome = await callbacks.handle(
            button.callback_data,
            actor_id=7,
            chat_id=CHAT_ID,
            message_id=9001,
        )
        hit = dealt[expected_page]
        card = CARDS[hit.key]
        assert outcome.photo_caption is not None and outcome.photo_path is not None
        assert Path(outcome.photo_path).name == card.image_file
        assert outcome.cache_key == f"tarot:{hit.key}"
        assert _header(outcome.photo_caption).startswith(
            f"<b>{POSITIONS_UK[expected_page]} — {card.title_uk}"
        )
        assert _meaning(hit) in outcome.photo_caption
        seen_photos.add(outcome.photo_path)
        assert outcome.post is not None
        screen = outcome.post
    assert len(seen_photos) == len({hit.key for hit in dealt})
