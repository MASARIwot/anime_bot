"""Café moderation: light threshold + funny/flirty tone; stickers on hard nudges."""

from __future__ import annotations

import pytest

from tests.yuko.helpers import build_turns, turn
from yuko.agents.triage import _PROMPT as TRIAGE_PROMPT
from yuko.db.blocklist_seed import DEFAULT_BLOCKLIST, SOFT_SEED_KEYWORDS
from yuko.i18n import en, uk
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.prompt_rules import PostgresPromptRuleRepository
from yuko.repositories.users import PostgresUserRepository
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


def test_staff_added_soft_word_still_auto_nudges() -> None:
    """Mods can raise the bar; staff-added terms are never soft-filtered."""
    keywords = ["тупий", "custombanter"]
    assert should_auto_nudge("custombanter tonight", keywords) is True


def test_nudge_copy_is_light_not_corporate() -> None:
    uk_line = nudge_text("uk", "Оля")
    en_line = nudge_text("en", "Olya")
    assert "Оля" in uk_line
    assert "Olya" in en_line
    assert uk_line == uk.NUDGE.format(name="Оля")
    assert en_line == en.NUDGE.format(name="Olya")
    # Funny café voice, not a lecture.
    assert "отрут" in uk_line.lower() or "кав" in uk_line.lower()
    assert "latte" in en_line.lower() or "venom" in en_line.lower()
    assert "forbidden" not in en_line.lower()
    assert "порушення" not in uk_line.lower()


def test_nudge_sticker_mood_exists_in_catalog() -> None:
    catalog = StickerCatalog.load()
    assert NUDGE_STICKER_MOOD in catalog.moods()
    assert catalog.file_id_for(NUDGE_STICKER_MOOD)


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
async def test_hard_nudge_includes_sticker_path(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, _reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(turn(text="іди нахуй"))
    assert result.kind == "nudge"
    assert result.sticker_mood == NUDGE_STICKER_MOOD
    assert result.messages[0].sticker_file_id
    assert "Оля" in result.messages[0].text
    assert "отрут" in result.messages[0].text.lower() or "кав" in result.messages[0].text.lower()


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
    # Seed still contains soft words for staff tools.
    mod = PostgresModerationRepository(sessions)
    await mod.seed_defaults_if_empty()
    keywords = [item.keyword for item in await mod.list_keywords()]
    assert "тупий" in {k.lower() for k in keywords}
    assert should_auto_nudge("ти тупий", keywords) is False
    assert should_auto_nudge("ти мудак", keywords) is True
