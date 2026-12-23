"""Hash-seeded tarot spreads deal from the committed Rider–Waite–Smith deck."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.yuko.fakes import FakeIntent, FakePollClient, FakePollDrafter, FakeReply
from tests.yuko.helpers import build_turns, turn, stepping_clock
from yuko.data.tarot import FULL_DECK, TAROT_IMAGE_DIR, TarotDeck
from yuko.domain.catalog_browse import parse_catalog_browse_ask
from yuko.data.tarot_reading import SPREAD_CUES
from yuko.domain.tarot import (
    SPREAD_READING_GUIDANCE,
    DealtCard,
    deal_from_seed,
    looks_like_tarot_spread,
    parse_tarot_spread_ask,
    spread_question,
    spread_seed,
)
from yuko.domain.turn import ReplyDraft
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.catalog_browse import CatalogBrowseService
from yuko.services.gate import decide
from yuko.services.polls import PollService, looks_like_poll_ask
from yuko.services.tarot import TarotSpreadService

SPREAD_ASK = "Розклади карти таро"
REPLY_SEED = "що буде з цією справою"
KEYS = tuple(card.key for card in FULL_DECK)


def test_spread_ask_is_not_a_poll_or_catalog_menu() -> None:
    parsed = parse_tarot_spread_ask(SPREAD_ASK)
    assert parsed is not None and parsed.count == 3
    assert parse_tarot_spread_ask("Юко, зроби розклад таро") is not None
    scatter = parse_tarot_spread_ask("Юко розкидай таро")
    assert scatter is not None and scatter.count == 3
    assert parse_tarot_spread_ask("розкинь карти таро") is not None
    assert looks_like_tarot_spread("Юко розкидай таро")
    for live in (
        "кинь таро",
        "Юко, кинь карти таро",
        "зроби таро",
        "Юко зроби мені таро",
        "таро на сьогодні",
        "погадай на таро",
        "tarot for today",
    ):
        hit = parse_tarot_spread_ask(live)
        assert hit is not None and hit.count == 3, live
    for not_a_deal in (
        "кинь картинку",
        "розкидай картинки",
        "що таке таро",
        "я хочу знати історію таро",
        "чому таро таке популярне",
    ):
        assert parse_tarot_spread_ask(not_a_deal) is None, not_a_deal
    one_named = parse_tarot_spread_ask("дай мені одну карту таро")
    assert one_named is not None and one_named.count == 1
    assert parse_tarot_spread_ask("tarot spread please") is not None
    one = parse_tarot_spread_ask("витягни одну карту таро")
    assert one is not None and one.count == 1
    assert parse_tarot_spread_ask("Зроби меню карток таро") is None
    assert parse_tarot_spread_ask("меню таро") is None
    assert parse_tarot_spread_ask("чому таро пов'язують із темними силами") is None
    assert parse_tarot_spread_ask("зроби опитування про таро") is None
    taro = parse_tarot_spread_ask("/taro")
    assert taro is not None and taro.count == 3
    mentioned = parse_tarot_spread_ask("/taro@mvsyukobot")
    assert mentioned is not None and mentioned.count == 3
    assert parse_tarot_spread_ask("/tarot") is None
    assert looks_like_tarot_spread("/taro")
    assert parse_catalog_browse_ask(SPREAD_ASK) is None
    assert parse_catalog_browse_ask("Зроби меню карток таро") is not None
    assert not looks_like_poll_ask(SPREAD_ASK)
    assert looks_like_tarot_spread(SPREAD_ASK)
    decision = decide(
        turn(text=SPREAD_ASK, chat_id=-1001393208724, chat_type="supergroup")
    )
    assert decision.should_reply is True
    assert decision.reason == "tarot"


def test_same_seed_deals_the_same_cards_and_reversals() -> None:
    first = deal_from_seed(SPREAD_ASK, KEYS, count=3)
    second = deal_from_seed(SPREAD_ASK, KEYS, count=3)
    assert first == second
    assert len(first) == 3
    assert len({card.key for card in first}) == 3
    other = deal_from_seed("інше повідомлення", KEYS, count=3)
    assert other != first
    reversed_flags = tuple(card.reversed for card in first)
    assert reversed_flags == tuple(card.reversed for card in second)
    orientations = {
        card.reversed
        for index in range(40)
        for card in deal_from_seed(f"seed-{index}", KEYS, count=3)
    }
    assert orientations == {False, True}


def test_reply_ask_reads_the_replied_message() -> None:
    assert (
        spread_question(
            ask_text=SPREAD_ASK,
            reply_text=REPLY_SEED,
            reply_to_message_id=44,
        )
        == REPLY_SEED
    )
    assert spread_question(ask_text=f"  {SPREAD_ASK} ") == SPREAD_ASK
    assert (
        spread_question(ask_text=SPREAD_ASK, reply_text="", reply_to_message_id=44)
        == SPREAD_ASK
    )
    on_reply = spread_seed(
        chat_id=-100,
        message_id=45,
        ask_text=SPREAD_ASK,
        reply_text=REPLY_SEED,
        reply_to_message_id=44,
    )
    plain = spread_seed(chat_id=-100, message_id=45, ask_text=SPREAD_ASK)
    assert REPLY_SEED in on_reply
    assert deal_from_seed(on_reply, KEYS, count=3) != deal_from_seed(plain, KEYS, count=3)


def test_reply_to_the_bot_reads_the_ask_not_the_bot_line() -> None:
    bot_line = "Як сценарну оцінку: приблизно 50% — затяжна війна"
    assert (
        spread_question(
            ask_text=SPREAD_ASK,
            reply_text=bot_line,
            reply_to_message_id=44,
            reply_to_bot=True,
        )
        == SPREAD_ASK
    )
    seed = spread_seed(
        chat_id=-100,
        message_id=45,
        ask_text=SPREAD_ASK,
        reply_text=bot_line,
        reply_to_message_id=44,
        reply_to_bot=True,
    )
    assert seed == spread_seed(chat_id=-100, message_id=45, ask_text=SPREAD_ASK)


def test_seed_is_keyed_to_the_asking_message() -> None:
    first = spread_seed(chat_id=-100, message_id=31, ask_text="/taro")
    assert first == spread_seed(chat_id=-100, message_id=31, ask_text="/taro")
    next_ask = spread_seed(chat_id=-100, message_id=32, ask_text="/taro")
    other_chat = spread_seed(chat_id=-200, message_id=31, ask_text="/taro")
    assert len({first, next_ask, other_chat}) == 3
    deals = {
        deal_from_seed(
            spread_seed(chat_id=-100, message_id=index, ask_text="/taro"),
            KEYS,
            count=3,
        )
        for index in range(1, 41)
    }
    assert len(deals) == 40
    same_reply = {
        deal_from_seed(
            spread_seed(
                chat_id=-100,
                message_id=index,
                ask_text="/taro",
                reply_text=REPLY_SEED,
                reply_to_message_id=40,
            ),
            KEYS,
            count=3,
        )
        for index in (41, 42)
    }
    assert len(same_reply) == 2
    assert spread_seed(chat_id=-100, message_id=None, ask_text="/taro") == "/taro"


def test_committed_deck_images_are_the_1909_rws_faces() -> None:
    source = (TAROT_IMAGE_DIR / "SOURCE.md").read_text(encoding="utf-8")
    assert "Rider–Waite–Smith" in source
    assert "Public domain" in source
    assert "1909" in source
    assert "hunchtarot.com" not in source.lower()
    cards = TarotDeck().cards()
    assert len(cards) == 78
    for card in cards:
        path = card.image_path
        assert path.is_file(), card.key
        header = path.read_bytes()[:3]
        assert header == b"\xff\xd8\xff", card.key
        assert path.stat().st_size < 250_000, card.key
    assert Path(TAROT_IMAGE_DIR / "00-fool.jpg").is_file()


def test_spread_cues_cover_the_full_deck() -> None:
    assert set(SPREAD_CUES) == {card.key for card in FULL_DECK}
    assert "Past / Now / Next together" in SPREAD_READING_GUIDANCE
    assert "tension" in SPREAD_READING_GUIDANCE
    assert "next step" in SPREAD_READING_GUIDANCE
    assert "Do not repeat each card gloss" in SPREAD_READING_GUIDANCE
    assert "Keep Ukrainian" in SPREAD_READING_GUIDANCE
    assert "Keep it short" in SPREAD_READING_GUIDANCE


def test_spread_service_uses_committed_images_and_short_uk_captions() -> None:
    request = turn(text=SPREAD_ASK)
    service = TarotSpreadService()
    messages = service.messages_for(request, language="uk")
    assert messages is not None
    assert len(messages) == 1
    page = messages[0]
    assert page.photo_path
    assert Path(page.photo_path).is_file()
    assert page.text.startswith("<b>Минуле — ")
    assert "Зараз — " not in page.text.split("<b>Разом:</b>")[0]
    assert "<b>Разом:</b> " in page.text
    assert " → " in page.text.split("<b>Разом:</b> ", 1)[1]
    assert "Наступний крок:" in page.text
    assert "минуле — " not in page.text
    assert "; зараз — " not in page.text
    assert "; далі — " not in page.text
    ask = parse_tarot_spread_ask(SPREAD_ASK)
    assert ask is not None
    dealt = service.deal_for_request(request, ask)
    cards = {card.key: card for card in FULL_DECK}
    for hit in dealt:
        blurb = cards[hit.key].blurb_uk.rstrip(".")
        summary = page.text.split("<b>Разом:</b> ", 1)[1]
        assert blurb not in summary
    assert "fortune" not in page.text.lower()
    assert len(page.text) < 1024


async def _wired(sessions, *, intent: str = "poll_create"):
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    pending = PostgresPendingActionRepository(sessions)
    messages = PostgresMessageRepository(sessions)
    moderation = PostgresModerationRepository(sessions)
    await moderation.seed_defaults_if_empty()
    drafter = FakePollDrafter()
    polls = PollService(pending, messages, drafter, client=FakePollClient())
    browse = CatalogBrowseService(pending)
    turns, reply, intent_agent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent),
        reply=FakeReply(ReplyDraft(text="MODEL_REPLY", language="uk")),
    )
    turns._polls = polls
    turns._catalog_browse = browse
    turns._tarot_spread = TarotSpreadService(pending=pending, clock=stepping_clock())
    return turns, polls, browse, drafter, reply, intent_agent, pending


@pytest.mark.asyncio
async def test_spread_ask_deals_cards_not_a_poll(sessions) -> None:
    turns, _polls, _browse, drafter, reply, intent, pending = await _wired(
        sessions, intent="poll_create"
    )
    result = await turns.handle(
        turn(
            text=SPREAD_ASK,
            chat_id=-1001393208724,
            chat_type="supergroup",
            display_name="Owner",
        )
    )
    assert result.kind == "reply"
    assert result.poll_prompt is None
    assert result.screen is not None
    assert "tarot_spread" in result.steps
    assert "catalog_browse" not in result.steps
    assert len(result.messages) == 1
    assert result.messages[0].photo_path
    assert result.screen is not None
    assert result.tarot_prompt is not None
    joined = result.messages[0].text
    assert joined.startswith("<b>Минуле — ")
    assert "Разом:" in joined
    assert " → " in joined.split("Разом:", 1)[1]
    assert "Опитування скасовано." not in joined
    assert "Чернетка опитування" not in joined
    assert drafter.calls == 0
    assert reply.calls == 0
    assert intent.calls == 0
    open_polls = await pending.list_open_for_owner(7, kind="poll_draft")
    assert open_polls == []


@pytest.mark.asyncio
async def test_scatter_phrase_deals_the_spread_not_model_prose(sessions) -> None:
    turns, _polls, _browse, drafter, reply, intent, _pending = await _wired(
        sessions, intent="none"
    )
    result = await turns.handle(
        turn(
            text="Юко розкидай таро",
            chat_id=-1001393208724,
            chat_type="supergroup",
            display_name="Owner",
        )
    )
    assert result.kind == "reply"
    assert "tarot_spread" in result.steps
    assert len(result.messages) == 1
    assert result.messages[0].photo_path
    assert result.messages[0].text.startswith("<b>Минуле — ")
    assert "<b>Разом:</b> " in result.messages[0].text
    assert result.screen is not None
    assert result.tarot_prompt is not None
    assert "MODEL_REPLY" not in result.messages[0].text
    assert reply.calls == 0
    assert intent.calls == 0
    assert drafter.calls == 0


@pytest.mark.asyncio
async def test_repeated_ask_deals_a_new_spread(sessions) -> None:
    turns, *_rest = await _wired(sessions, intent="none")
    first = await turns.handle(turn(text=SPREAD_ASK, telegram_message_id=31))
    second = await turns.handle(turn(text=SPREAD_ASK, telegram_message_id=32))
    assert [message.text for message in first.messages] != [
        message.text for message in second.messages
    ]
    first_summary = first.messages[0].text.split("<b>Разом:</b> ", 1)[1]
    second_summary = second.messages[0].text.split("<b>Разом:</b> ", 1)[1]
    assert first_summary != second_summary


def test_same_request_redeals_the_same_spread() -> None:
    service = TarotSpreadService()
    ask = parse_tarot_spread_ask(SPREAD_ASK)
    assert ask is not None
    request = turn(text=SPREAD_ASK, telegram_message_id=31)
    assert service.deal_for_request(request, ask) == service.deal_for_request(
        turn(text=SPREAD_ASK, telegram_message_id=31), ask
    )
    assert service.deal_for_request(request, ask) != service.deal_for_request(
        turn(text=SPREAD_ASK, telegram_message_id=31, chat_id=-200), ask
    )


@pytest.mark.asyncio
async def test_reply_spread_reads_the_replied_message(sessions) -> None:
    turns, *_rest = await _wired(sessions, intent="none")
    replied = await turns.handle(
        turn(
            text="Юко, розклад таро",
            telegram_message_id=41,
            reply_to_message_id=40,
            reply_to_user_id=8,
            reply_text=REPLY_SEED,
        )
    )
    reworded = await turns.handle(
        turn(
            text="розклади карти таро будь ласка",
            telegram_message_id=41,
            reply_to_message_id=40,
            reply_to_user_id=8,
            reply_text=REPLY_SEED,
        )
    )
    next_reply = await turns.handle(
        turn(
            text="Юко, розклад таро",
            telegram_message_id=42,
            reply_to_message_id=40,
            reply_to_user_id=8,
            reply_text=REPLY_SEED,
        )
    )
    plain = await turns.handle(turn(text="Юко, розклад таро", telegram_message_id=41))
    replied_texts = [message.text for message in replied.messages]
    assert replied_texts == [message.text for message in reworded.messages]
    assert replied_texts != [message.text for message in next_reply.messages]
    assert replied_texts != [message.text for message in plain.messages]


@pytest.mark.asyncio
async def test_taro_command_deals_the_same_reply_seed_as_the_phrase(sessions) -> None:
    turns, *_rest = await _wired(sessions, intent="none")
    phrase = await turns.handle(
        turn(
            text="Юко, розклад таро",
            telegram_message_id=51,
            reply_to_message_id=50,
            reply_to_user_id=8,
            reply_text=REPLY_SEED,
        )
    )
    command = await turns.handle(
        turn(
            text="/taro",
            telegram_message_id=51,
            reply_to_message_id=50,
            reply_to_user_id=8,
            reply_text=REPLY_SEED,
        )
    )
    group = await turns.handle(
        turn(
            text="/taro",
            chat_id=-1001393208724,
            chat_type="supergroup",
            telegram_message_id=53,
        )
    )
    assert "tarot_spread" in phrase.steps
    assert "tarot_spread" in command.steps
    assert "tarot_spread" in group.steps
    assert [message.text for message in command.messages] == [
        message.text for message in phrase.messages
    ]
    assert len(group.messages) == 1
    assert "<b>Разом:</b> " in group.messages[0].text


@pytest.mark.asyncio
async def test_spread_ask_does_not_cancel_copy_as_poll_when_a_draft_is_open(
    sessions,
) -> None:
    turns, polls, _browse, drafter, reply, _intent, pending = await _wired(
        sessions, intent="none"
    )
    draft = await turns.handle(turn(text="Юко, зроби опитування", telegram_message_id=20))
    assert draft.poll_prompt is not None
    open_before = await pending.list_open_for_owner(7, kind="poll_draft")
    prompt_id = open_before[0].prompt_message_id or 77
    await polls.bind_prompts(draft.poll_prompt.prompt_ids, prompt_id, draft.poll_prompt.reply_id)
    result = await turns.handle(
        turn(
            text=SPREAD_ASK,
            telegram_message_id=21,
            reply_to_message_id=prompt_id,
            reply_to_user_id=99,
        )
    )
    text = "\n".join(message.text for message in result.messages)
    assert "Опитування скасовано." not in text
    assert result.poll_prompt is None
    assert "tarot_spread" in result.steps
    assert reply.calls == 0
    leftover = await pending.list_open_for_owner(7, kind="poll_draft")
    assert leftover == []
    assert drafter.calls == 1


def test_one_card_spread_is_not_a_three_card_pager() -> None:
    request = turn(text="витягни одну карту таро")
    view = TarotSpreadService().view_for(request, language="uk")
    assert view is not None
    assert view.screen is None
    assert view.prompt is None
    assert view.message.photo_path
    assert view.message.text.startswith("<b>Карта — ")
    assert "Ця карта" not in view.message.text
    assert "наступний крок" not in view.message.text
    assert "Минуле" not in view.message.text
    assert "Попередня" not in view.message.text


def test_live_sample_summary_is_a_synthesis_not_three_glosses() -> None:
    service = TarotSpreadService()
    dealt = (
        DealtCard(key="wands-10", reversed=False),
        DealtCard(key="pentacles-09", reversed=False),
        DealtCard(key="pentacles-13", reversed=True),
    )
    summary = service.synthesis_for(dealt, language="uk")
    assert summary.startswith(
        "<b>Разом:</b> Десятка Жезлів → Дев'ятка Пентаклів → Королева Пентаклів. "
    )
    assert "тягнуть у різні боки" in summary
    assert "Королева Пентаклів лежить перевернутою картою" in summary
    assert "Наступний крок:" in summary
    assert "минуле — " not in summary
    assert "Важкий вантаж, який уже час скласти" not in summary
    assert "Свій сад і самостійний достаток" not in summary
    assert "практична турбота і вміння облаштувати" not in summary
    assert summary == service.synthesis_for(dealt, language="uk")
    assert len(summary) < 320
    assert "поступається" not in summary


def test_synthesis_copy_stays_case_safe_across_many_deals() -> None:
    service = TarotSpreadService()
    for index in range(200):
        dealt = deal_from_seed(f"case-{index}", KEYS, count=3)
        summary = service.synthesis_for(dealt, language="uk")
        assert summary.startswith("<b>Разом:</b> ")
        assert summary.count(" → ") == 2
        assert summary.endswith(".")
        assert "Наступний крок: " in summary
        assert "поступається" not in summary
        assert "«" not in summary
        assert len(summary) < 360
        english = service.synthesis_for(dealt, language="en")
        assert english.startswith("<b>The spread:</b> ")
        assert english.count(" → ") == 2
        assert "Next step: " in english


@pytest.mark.asyncio
async def test_persona_forbids_model_written_spreads(sessions) -> None:
    from yuko.repositories.menu import PostgresMenuRepository
    from yuko.repositories.prompt_rules import PostgresPromptRuleRepository
    from yuko.services.persona import PersonaBuilder
    from yuko.services.stickers import StickerCatalog

    builder = PersonaBuilder(
        PostgresPromptRuleRepository(sessions),
        PostgresMenuRepository(sessions),
        StickerCatalog.load(),
    )
    prompt = await builder.build(
        chat_type="supergroup",
        language="uk",
        vibe=None,
        context="(none)",
    )
    assert "Never write out a tarot spread or invent drawn cards" in prompt
    assert "/taro" in prompt


# Ordinary café chat that shares stems with tarot asks: schedules, maps,
# potatoes, enemies, credit cards, pictures.
NOT_TAROT = (
    "Я витягнув картоплю з печі",
    "ворожі юніти на карті вже біля бази",
    "ворожі юніти на карті",
    "Скинь розклад автобусів і карту маршруту",
    "I was reading about credit cards",
    "потягнув картинку з інету",
    "розклад пар на завтра",
    "глянь на карту, ми тут",
    "витягни картку з гаманця",
    "дай мені карту метро",
    "кинь картинку",
    "я тягну валізу",
    "draw me a picture",
    "deal with it",
    "pull request is ready",
)

TAROT_ASKS = (
    ("Юко розкидай таро", 3),
    ("кинь таро", 3),
    ("таро на сьогодні", 3),
    ("Розклади карти таро", 3),
    ("розкинь карти", 3),
    ("витягни мені одну карту", 1),
    ("draw a card", 1),
    ("поворожи на таро", 3),
    ("/taro", 3),
)


@pytest.mark.parametrize("text", NOT_TAROT)
def test_non_tarot_chat_is_not_a_spread_and_keeps_the_gate_closed(text: str) -> None:
    assert parse_tarot_spread_ask(text) is None
    decision = decide(turn(text=text, chat_id=-1001393208724, chat_type="supergroup"))
    assert decision.reason != "tarot"
    assert decision.should_reply is False


@pytest.mark.parametrize(("text", "count"), TAROT_ASKS)
def test_tarot_asks_still_deal(text: str, count: int) -> None:
    parsed = parse_tarot_spread_ask(text)
    assert parsed is not None and parsed.count == count
