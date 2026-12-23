"""Café moderation: light threshold + funny/flirty tone; stickers on hard nudges."""

from __future__ import annotations

import pytest

from tests.yuko.helpers import build_turns, turn
from yuko.agents.triage import _PROMPT as TRIAGE_PROMPT
from yuko.db.blocklist_seed import DEFAULT_BLOCKLIST, SOFT_SEED_KEYWORDS
from yuko.i18n import en, uk
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.prompt_rules import PostgresPromptRuleRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.cafe_nudge import CAFE_NUDGE_MOODS, cafe_nudge_tags, nudge_templates, pick_cafe_nudge
from yuko.services.moderation import (
    NUDGE_STICKER_MOOD,
    auto_nudge_keywords,
    matches_blocklist,
    nudge_text,
    should_auto_nudge,
)
from yuko.services.persona import PersonaBuilder
from yuko.services.stickers import StickerCatalog


def test_soft_seed_skips_auto_nudge_but_still_matches_blocklist() -> None:
    keywords = list(DEFAULT_BLOCKLIST)
    assert "тупий" in SOFT_SEED_KEYWORDS
    assert matches_blocklist("ти тупий сьогодні", keywords) is True
    assert should_auto_nudge("ти тупий сьогодні", keywords) is False
    assert should_auto_nudge("stupid joke lol", keywords) is False
    assert should_auto_nudge("блять, знову лаги", keywords) is False


def test_hard_abuse_and_threats_still_auto_nudge() -> None:
    keywords = list(DEFAULT_BLOCKLIST)
    assert should_auto_nudge("ти мудак", keywords) is True
    assert should_auto_nudge("іди нахуй", keywords) is True
    assert should_auto_nudge("hate you", keywords) is True
    # Apostrophe in seed phrase must still match after punctuation normalize.
    assert should_auto_nudge("вб'ю тебе", keywords) is True
    assert should_auto_nudge("вбий себе", keywords) is True
    hard = auto_nudge_keywords(keywords)
    assert "тупий" not in {item.lower() for item in hard}
    assert "мудак" in {item.lower() for item in hard}
    assert should_auto_nudge("Сука", keywords) is True
    assert should_auto_nudge("Криворукі дибіли", keywords) is True
    assert should_auto_nudge("ти дебіл", keywords) is True


def test_staff_added_soft_word_still_auto_nudges() -> None:
    """Mods can raise the bar; staff-added terms are never soft-filtered."""
    keywords = ["тупий", "custombanter"]
    assert should_auto_nudge("custombanter tonight", keywords) is True


def test_nudge_copy_is_light_not_corporate() -> None:
    uk_line = nudge_text("uk", "Оля", seed="classic-check")
    en_line = nudge_text("en", "Olya", seed="classic-check")
    assert "Оля" in uk_line
    assert "Olya" in en_line
    # Funny café voice, not a lecture — every template stays PG-13 café.
    for line in nudge_templates("uk"):
        filled = line.format(name="Оля")
        assert "Оля" in filled
        assert "порушення" not in filled.lower()
        assert "заборонен" not in filled.lower()
    for line in nudge_templates("en"):
        filled = line.format(name="Olya")
        assert "Olya" in filled
        assert "forbidden" not in filled.lower()
        assert "violation" not in filled.lower()
    # Classic line still exists as the baseline UA voice.
    assert uk.NUDGE.format(name="Оля") in {
        t.format(name="Оля") for t in nudge_templates("uk")
    }
    assert en.NUDGE.format(name="Olya") in {
        t.format(name="Olya") for t in nudge_templates("en")
    }
    uk_cues = ("отрут", "кав", "чай", "лат", "цукр", "меню", "бариста", "сезон", "арена", "клоун", "піна")
    en_cues = ("latte", "venom", "coffee", "tea", "café", "cafe", "clown", "sugar", "menu", "foam", "barista", "arena", "finale")
    assert any(cue in uk_line.lower() for cue in uk_cues)
    assert any(cue in en_line.lower() for cue in en_cues)


def test_nudge_pool_has_rich_variety() -> None:
    tags = set(cafe_nudge_tags())
    assert len(tags) >= 6
    assert {"classic", "clown", "shy", "anime", "barista"} <= tags
    # Different seeds → different lines across the pool (not a single fixed string).
    lines = {
        pick_cafe_nudge("uk", "Oleksandr", trigger_text="сука", seed=str(i)).text
        for i in range(40)
    }
    assert len(lines) >= 3
    moods = {
        pick_cafe_nudge("uk", "Oleksandr", trigger_text="сука", seed=str(i)).mood
        for i in range(40)
    }
    assert moods <= set(CAFE_NUDGE_MOODS)
    assert moods & {"warn-light", "shy", "clown"}


def test_nudge_uses_recent_context_lightly() -> None:
    coffee = pick_cafe_nudge(
        "uk",
        "Оля",
        trigger_text="мудак",
        recent_context="хтось питав лате з меню",
        seed="0",
    )
    anime = pick_cafe_nudge(
        "uk",
        "Оля",
        trigger_text="мудак",
        recent_context="нове аніме сезон опенінг",
        seed="0",
    )
    hard = pick_cafe_nudge(
        "uk",
        "Оля",
        trigger_text="іди нахуй",
        recent_context="",
        seed="0",
    )
    assert coffee.tag in {"barista", "foam", "menu", "sugar", "classic", "shy", "clown"}
    assert anime.tag in {"anime", "shy", "classic", "clown"}
    # Hard trigger with no extra chat still stays in the café pool (including foam/menu spice).
    assert hard.tag in set(cafe_nudge_tags())
    assert hard.mood in CAFE_NUDGE_MOODS
    assert "Оля" in hard.text
    coffee_pool = {
        pick_cafe_nudge(
            "uk", "Оля", trigger_text="мудак", recent_context="лате кава меню", seed=str(i)
        ).tag
        for i in range(20)
    }
    assert coffee_pool & {"barista", "foam", "menu", "sugar", "classic"}
    anime_pool = {
        pick_cafe_nudge(
            "uk", "Оля", trigger_text="мудак", recent_context="аніме сезон серія", seed=str(i)
        ).tag
        for i in range(20)
    }
    assert "anime" in anime_pool or "shy" in anime_pool


def test_nudge_sticker_mood_exists_in_catalog() -> None:
    catalog = StickerCatalog.load()
    assert NUDGE_STICKER_MOOD in catalog.moods()
    assert catalog.file_id_for(NUDGE_STICKER_MOOD)
    assert set(CAFE_NUDGE_MOODS) == {"warn-light", "shy", "clown"}
    assert set(catalog.cafe_mod_moods()) == {"shy", "warn-light", "clown"}
    for mood in CAFE_NUDGE_MOODS:
        assert catalog.file_id_for(mood), mood
        assert catalog.pick_cafe_mod_mood(mood) == mood


def test_triage_prompt_keeps_hard_line_without_over_moderating() -> None:
    lower = TRIAGE_PROMPT.lower()
    assert "spam" in lower
    assert "abuse" in lower
    assert "bot" in lower
    assert "flirty" in lower or "teasing" in lower or "banter" in lower
    assert "pg-13" in lower or "café" in lower or "cafe" in lower


@pytest.mark.asyncio
async def test_mild_insult_does_not_nudge_in_cafe_turn(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(turn(text="ти тупий"))
    assert result.kind != "nudge"
    # Gate may silence ambient group chat; either way the model path is fine.
    assert "moderate" in result.steps


@pytest.mark.asyncio
async def test_misspelled_debil_nudges_in_cafe_turn(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Сашко")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(turn(text="Криворукі дибіли", telegram_message_id=93))
    assert result.kind == "nudge"
    assert "Оля" in result.messages[0].text
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_hard_nudge_includes_sticker_path(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, _reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(turn(text="іди нахуй"))
    assert result.kind == "nudge"
    assert result.sticker_mood in CAFE_NUDGE_MOODS
    assert result.messages[0].sticker_file_id
    assert "Оля" in result.messages[0].text
    lower = result.messages[0].text.lower()
    assert any(cue in lower for cue in ("отрут", "кав", "чай", "цукр", "лате", "клоун", "меню", "аромат"))


@pytest.mark.asyncio
async def test_suka_nudge_uses_context_and_cafe_mood(sessions) -> None:
    """Live-shaped: «Сука» → funny café nudge; recent coffee chat can flavor it."""
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Oleksandr")
    messages = PostgresMessageRepository(sessions)
    await messages.add(
        chat_id=-100,
        thread_id=0,
        user_id=3,
        role="user",
        content="а мені лате з меню, будь ласка",
        telegram_message_id=1,
    )
    turns, _reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(turn(text="Сука", display_name="Oleksandr", telegram_message_id=2))
    assert result.kind == "nudge"
    assert "Oleksandr" in result.messages[0].text
    assert result.sticker_mood in CAFE_NUDGE_MOODS
    assert result.messages[0].sticker_file_id
    # Still café voice, not a staff lecture.
    assert "порушення" not in result.messages[0].text.lower()


@pytest.mark.asyncio
async def test_persona_and_seed_align_with_light_cafe_policy(sessions) -> None:
    stickers = StickerCatalog.load()
    builder = PersonaBuilder(
        PostgresPromptRuleRepository(sessions),
        PostgresMenuRepository(sessions),
        stickers,
    )
    group = await builder.build(
        chat_type="supergroup",
        language="uk",
        vibe=None,
        context="(none)",
    )
    assert "light and funny" in group.lower()
    assert "flirty" in group.lower()
    assert "over-moderate" in group.lower() or "banter" in group.lower()
    assert "clown" in group.lower()
    # Seed still contains soft words for staff tools.
    mod = PostgresModerationRepository(sessions)
    await mod.seed_defaults_if_empty()
    keywords = [item.keyword for item in await mod.list_keywords()]
    assert "тупий" in {k.lower() for k in keywords}
    assert should_auto_nudge("ти тупий", keywords) is False
    assert should_auto_nudge("ти мудак", keywords) is True
