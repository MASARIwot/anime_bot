"""Live tarot-menu ask must open the catalog grid, not a poll."""

from __future__ import annotations

import pytest

from tests.yuko.fakes import FakeIntent, FakePollClient, FakePollDrafter, FakeReply
from tests.yuko.helpers import build_turns, turn
from yuko.data.tarot import FULL_DECK, MAJOR_ARCANA, TarotDeck
from yuko.domain.catalog_browse import parse_catalog_browse_ask
from yuko.domain.turn import ReplyDraft
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.catalog_browse import CatalogBrowseService
from yuko.services.gate import decide
from yuko.services.memory import MemoryService
from yuko.services.polls import PollService, looks_like_poll_ask
from yuko.services.privacy import PrivacyService

TAROT_MENU_ASK = "Зроби меню карток таро"
CANCELLED = "Опитування скасовано."


def test_tarot_menu_ask_is_catalog_browse_not_a_poll() -> None:
    parsed = parse_catalog_browse_ask(TAROT_MENU_ASK)
    assert parsed is not None and parsed.set_id == "tarot:cards"
    assert parse_catalog_browse_ask("меню таро") is not None
    assert parse_catalog_browse_ask("tarot card menu") is not None
    assert parse_catalog_browse_ask("чому таро пов'язують із темними силами") is None
    assert not looks_like_poll_ask(TAROT_MENU_ASK)
    decision = decide(
        turn(text=TAROT_MENU_ASK, chat_id=-1001393208724, chat_type="supergroup")
    )
    assert decision.should_reply is True
    assert decision.reason == "catalog"


def test_tarot_deck_has_major_arcana_with_images() -> None:
    deck = TarotDeck()
    cards = deck.menu_cards()
    assert cards == MAJOR_ARCANA
    assert len(cards) == 22
    assert cards[0].title_uk == "Блазень"
    assert all(card.image_url.startswith("https://upload.wikimedia.org/") for card in cards)
    assert deck.cards() == FULL_DECK
    assert len(deck.cards()) == 78
    assert all(card.image_path.is_file() for card in deck.cards())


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
    return turns, polls, browse, drafter, reply, intent_agent, pending


@pytest.mark.asyncio
async def test_exact_tarot_menu_ask_opens_card_menu_not_poll(sessions) -> None:
    turns, _polls, _browse, drafter, reply, intent, pending = await _wired(
        sessions, intent="poll_create"
    )
    result = await turns.handle(
        turn(
            text=TAROT_MENU_ASK,
            chat_id=-1001393208724,
            chat_type="supergroup",
            display_name="Owner",
        )
    )
    assert result.kind == "reply"
    assert result.poll_prompt is None
    assert result.screen is not None
    text = result.messages[0].text
    assert "Карти Таро" in text
    assert "Обери карту" in text
    assert CANCELLED not in text
    assert "Чернетка опитування" not in text
    assert "Блазень" in {button.text for row in result.screen.rows for button in row}
    assert drafter.calls == 0
    assert reply.calls == 0
    assert intent.calls == 0
    assert "catalog_browse" in result.steps
    open_polls = await pending.list_open_for_owner(7, kind="poll_draft")
    assert open_polls == []


@pytest.mark.asyncio
async def test_tarot_menu_ask_does_not_cancel_or_redraft_an_open_poll(sessions) -> None:
    turns, polls, _browse, drafter, reply, _intent, pending = await _wired(
        sessions, intent="none"
    )
    draft = await turns.handle(turn(text="Юко, зроби опитування", telegram_message_id=20))
    assert draft.poll_prompt is not None
    open_before = await pending.list_open_for_owner(7, kind="poll_draft")
    assert open_before
    prompt_id = open_before[0].prompt_message_id or 77
    await polls.bind_prompts(draft.poll_prompt.prompt_ids, prompt_id, draft.poll_prompt.reply_id)
    result = await turns.handle(
        turn(
            text=TAROT_MENU_ASK,
            telegram_message_id=21,
            reply_to_message_id=prompt_id,
            reply_to_user_id=99,
        )
    )
    text = result.messages[0].text if result.messages else ""
    assert CANCELLED not in text
    assert result.poll_prompt is None
    assert result.screen is not None
    assert "Карти Таро" in text
    assert reply.calls == 0
    leftover = await pending.list_open_for_owner(7, kind="poll_draft")
    assert leftover == []
    # The first poll ask drafted once; the tarot menu must not draft again.
    assert drafter.calls == 1
