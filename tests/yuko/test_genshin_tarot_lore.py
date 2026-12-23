"""Live failure #143: tarot on Genshin lore, then a lore check via Steam."""

from __future__ import annotations

import pytest

from tests.yuko.fakes import FakeGenshinCatalog, FakeIntent, FakeReply, FakeSteam, FakeWeb
from tests.yuko.helpers import build_turns, turn
from yuko.domain.tarot import parse_tarot_spread_ask
from yuko.domain.turn import ReplyDraft
from yuko.integrations.franchise import CatalogRegistry
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.gate import decide

LIVE_LORE = (
    "Там було так Гіперборея востала (з нульовою сошедшою + койтар), цивілізація "
    "обнулилася, а залишки заховали у просторі між границею і космосом декілька "
    "десятків тисяч років\n\n"
    "Анастасія колупалася у тому просторі і пробила діру декілька тисяч років тому "
    "(багато було дітей), але вона забула батька. Ці діти заснували каенріах де був "
    "близнюк і всі зацікавлені завалити порядок, але фанет обнулив і каенріах, за це "
    "фанет отримав прокляття від сошедшого, царіца якось вижила і стала архонтом "
    "після мономаха після катастрофи"
)
LIVE_TAROT_TYPO = "Юко рлзкинь таро на це"
LIVE_TAROT_OK = "Юко розкинь таро на це"
LIVE_CHECK = "Ну перевіряй"


class _LoreGenshinCatalog(FakeGenshinCatalog):
    """Match the live lore cue «архонт», same as Project Amber keywords."""

    def matches(self, text: str) -> bool:
        lower = (text or "").lower()
        return super().matches(text) or "архонт" in lower


def test_correct_tarot_ask_on_lore_already_parses() -> None:
    """Lore in the replied message is not what blocked the deal."""
    parsed = parse_tarot_spread_ask(LIVE_TAROT_OK)
    assert parsed is not None and parsed.count == 3
    decision = decide(
        turn(
            text=LIVE_TAROT_OK,
            chat_type="supergroup",
            reply_to_message_id=40,
            reply_to_user_id=8,
            reply_text=LIVE_LORE,
        )
    )
    assert decision.should_reply is True


def test_live_typo_tarot_ask_is_a_spread() -> None:
    parsed = parse_tarot_spread_ask(LIVE_TAROT_TYPO)
    assert parsed is not None and parsed.count == 3
    assert parse_tarot_spread_ask("рлзкинь таро на це") is not None
    assert parse_tarot_spread_ask("розкажи таро") is None
    assert parse_tarot_spread_ask("кнь таро") is None


@pytest.mark.asyncio
async def test_tarot_reply_to_genshin_lore_deals_cards(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Oleksandr")
    turns, reply, intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="MODEL_REFUSAL", language="uk")),
        catalogs=CatalogRegistry((_LoreGenshinCatalog(),)),
        steam=FakeSteam(miss=True),
        web=FakeWeb(),
    )
    for ask in (LIVE_TAROT_OK, LIVE_TAROT_TYPO):
        result = await turns.handle(
            turn(
                text=ask,
                chat_type="private",
                chat_id=7,
                telegram_message_id=41 if ask == LIVE_TAROT_OK else 42,
                reply_to_message_id=40,
                reply_to_user_id=8,
                reply_text=LIVE_LORE,
            )
        )
        assert result.kind == "reply", ask
        assert "tarot_spread" in result.steps, ask
        assert result.messages[0].photo_path, ask
        assert "Разом:" in result.messages[0].text, ask
        assert "MODEL_REFUSAL" not in result.messages[0].text, ask
    assert reply.calls == 0
    assert intent.calls == 0


async def _check_turns(sessions, *, intent: str, query: str | None):
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Oleksandr")
    messages = PostgresMessageRepository(sessions)
    await messages.add(
        chat_id=-100,
        thread_id=0,
        user_id=8,
        role="user",
        content=LIVE_LORE,
        telegram_message_id=40,
    )
    await messages.add(
        chat_id=-100,
        thread_id=0,
        user_id=99,
        role="assistant",
        content=(
            "Можу розібрати, що в цій версії справді підтверджено грою, а що домисли."
        ),
        telegram_message_id=43,
    )
    steam = FakeSteam(miss=True)
    web = FakeWeb()
    catalog = _LoreGenshinCatalog()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent=intent, query=query),
        reply=FakeReply(ReplyDraft(text="Глянула джерела.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
        steam=steam,
        web=web,
        anime=None,
    )
    return turns, reply, steam, web, catalog


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("intent", "query"),
    (
        ("steam_search", "Genshin Impact"),
        ("game_search", "Genshin Impact"),
        ("none", None),
    ),
)
async def test_lore_check_uses_catalog_or_web_not_steam(sessions, intent, query) -> None:
    turns, reply, steam, web, catalog = await _check_turns(
        sessions, intent=intent, query=query
    )
    result = await turns.handle(
        turn(
            text=LIVE_CHECK,
            telegram_message_id=44,
            reply_to_message_id=43,
            reply_to_user_id=99,
            reply_text="Можу натомість розібрати лор.",
        )
    )
    assert result.kind == "reply"
    assert steam.calls == []
    prompt = reply.last_user_text
    assert "Пошук у Steam" not in prompt
    assert "Steam store lookup" not in prompt
    assert web.context_calls or catalog.calls
    joined = " ".join(web.context_calls) + " " + " ".join(catalog.calls) + " " + prompt
    assert "архонт" in joined.lower() or "каенріах" in joined.lower() or "Genshin" in joined
