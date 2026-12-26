"""Memory screens show natural fact text, never a raw internal key."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from yuko.agents.deps import AgentDeps
from yuko.domain.fact_display import FactDisplay
from yuko.domain.turn import RememberCandidate
from yuko.domain.view import ConfirmationPrompt
from yuko.i18n import en, uk
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.callbacks import CallbackService
from yuko.services.memory import MemoryService, callback_data
from yuko.services.privacy import PrivacyService

DISPLAY = FactDisplay()
RAW_KEY = "possible_favorite_anime"
UA_VALUE = "Можливо, улюблене аніме користувача — Фрірен"
EN_VALUE = "Maybe the user's favorite anime is Frieren"


def test_ukrainian_identifier_key_shows_only_the_value() -> None:
    assert DISPLAY.line(RAW_KEY, UA_VALUE, "uk") == UA_VALUE
    assert RAW_KEY not in DISPLAY.line(RAW_KEY, UA_VALUE, "uk")
    assert "possible favorite anime" not in DISPLAY.line(RAW_KEY, UA_VALUE, "uk")


def test_ukrainian_natural_key_stays_visible() -> None:
    assert DISPLAY.line("улюблене аніме", "Фрірен", "uk") == "улюблене аніме: Фрірен"


def test_english_identifier_key_becomes_a_readable_label() -> None:
    line = DISPLAY.line(RAW_KEY, EN_VALUE, "en")
    assert RAW_KEY not in line
    assert line == f"possible favorite anime: {EN_VALUE}"


def test_english_ukrainian_key_shows_only_the_value() -> None:
    assert DISPLAY.line("улюблене аніме", EN_VALUE, "en") == EN_VALUE


def test_english_mixed_script_key_shows_only_the_value() -> None:
    assert DISPLAY.line("улюблене аніме Frieren", EN_VALUE, "en") == EN_VALUE


def test_ukrainian_mixed_script_key_shows_only_the_value() -> None:
    line = DISPLAY.line("favorite_anime_фрірен", UA_VALUE, "uk")
    assert line == UA_VALUE
    assert "favorite" not in line
    assert "favorite_anime_фрірен" not in line


def test_english_concatenated_key_shows_only_the_value() -> None:
    line = DISPLAY.line("favoriteanime", EN_VALUE, "en")
    assert line == EN_VALUE
    assert "favoriteanime" not in line


def _memory_stub() -> MemoryService:
    return MemoryService(facts=MagicMock(), pending=MagicMock())


def _prompt(*, language: str, value: str) -> ConfirmationPrompt:
    return ConfirmationPrompt(
        key=RAW_KEY,
        value=value,
        language=language,
        origin_chat_id=11,
        save_action_id="saveTok",
        skip_action_id="skipTok",
    )


def test_ukrainian_confirmation_hides_the_raw_key() -> None:
    screen = _memory_stub().confirmation_screen(_prompt(language="uk", value=UA_VALUE))
    assert RAW_KEY not in screen.text
    assert UA_VALUE in screen.text
    assert screen.text.startswith("Зберегти це?")
    assert uk.MEMORY_SAVE == screen.rows[0][0].text


def test_english_confirmation_hides_the_raw_key() -> None:
    screen = _memory_stub().confirmation_screen(_prompt(language="en", value=EN_VALUE))
    assert RAW_KEY not in screen.text
    assert EN_VALUE in screen.text
    assert "possible favorite anime" in screen.text
    assert screen.text.startswith("Save this?")
    assert en.MEMORY_SAVE == screen.rows[0][0].text


def _memory(sessions) -> MemoryService:
    return MemoryService(
        PostgresFactRepository(sessions),
        PostgresPendingActionRepository(sessions),
    )


def _callbacks(sessions) -> CallbackService:
    return CallbackService(
        PostgresPendingActionRepository(sessions),
        _memory(sessions),
        PrivacyService(PostgresUserRepository(sessions)),
        PostgresUserRepository(sessions),
    )


async def _save_action(sessions, user_id: int, key: str) -> str:
    pending = PostgresPendingActionRepository(sessions)
    for action in await pending.list_open_for_owner(user_id, "confirm_fact"):
        if action.payload.get("decision") == "save" and action.payload.get("key") == key:
            return action.id
    raise AssertionError(f"no save action for {key}")


@pytest.mark.asyncio
async def test_ukrainian_memory_list_and_save_hide_the_raw_key(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=11, first_name="Оля")
    facts = PostgresFactRepository(sessions)
    await facts.upsert(
        user_id=11,
        origin_chat_id=11,
        key=RAW_KEY,
        value=UA_VALUE,
        sensitivity="ordinary",
        confirmed=True,
    )
    listed = await _memory(sessions).memory_screen(user_id=11, chat_id=11, language="uk")
    assert RAW_KEY not in listed.text
    assert UA_VALUE in listed.text
    grouped = await _memory(sessions).memory_screen(
        user_id=11, chat_id=11, language="uk", grouped=True
    )
    assert RAW_KEY not in grouped.text
    assert UA_VALUE in grouped.text
    stored = await facts.get(11, 11, RAW_KEY)
    assert stored is not None and stored.key == RAW_KEY and stored.value == UA_VALUE

    memory = _memory(sessions)
    prompts = await memory.apply(
        user_id=11,
        chat_id=11,
        thread_id=0,
        candidates=(RememberCandidate(key=RAW_KEY, value=UA_VALUE, sensitivity="uncertain"),),
        deps=AgentDeps(chat_id=11, user_id=11, chat_type="private", language="uk", recalled_context=""),
        language="uk",
    )
    assert prompts
    confirm = memory.confirmation_screen(prompts[0])
    assert RAW_KEY not in confirm.text
    assert UA_VALUE in confirm.text
    save_id = await _save_action(sessions, 11, RAW_KEY)
    saved = await _callbacks(sessions).handle(callback_data(save_id, "save"), 11)
    assert saved.edit is not None
    assert RAW_KEY not in saved.edit.text
    assert UA_VALUE in saved.edit.text
    assert saved.edit.text.startswith("Збережено.")
    stored = await facts.get(11, 11, RAW_KEY)
    assert stored is not None and stored.key == RAW_KEY


@pytest.mark.asyncio
async def test_english_memory_list_and_save_hide_the_raw_key(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=12, first_name="Ira")
    facts = PostgresFactRepository(sessions)
    await facts.upsert(
        user_id=12,
        origin_chat_id=12,
        key=RAW_KEY,
        value=EN_VALUE,
        sensitivity="ordinary",
        confirmed=True,
    )
    listed = await _memory(sessions).memory_screen(user_id=12, chat_id=12, language="en")
    assert RAW_KEY not in listed.text
    assert EN_VALUE in listed.text
    assert "possible favorite anime" in listed.text

    memory = _memory(sessions)
    prompts = await memory.apply(
        user_id=12,
        chat_id=12,
        thread_id=0,
        candidates=(RememberCandidate(key=RAW_KEY, value=EN_VALUE, sensitivity="uncertain"),),
        deps=AgentDeps(chat_id=12, user_id=12, chat_type="private", language="en", recalled_context=""),
        language="en",
    )
    assert prompts
    confirm = memory.confirmation_screen(prompts[0])
    assert RAW_KEY not in confirm.text
    save_id = await _save_action(sessions, 12, RAW_KEY)
    saved = await _callbacks(sessions).handle(callback_data(save_id, "save"), 12)
    assert saved.edit is not None
    assert RAW_KEY not in saved.edit.text
    assert EN_VALUE in saved.edit.text
    assert "possible favorite anime" in saved.edit.text
    assert saved.edit.text.startswith("Saved.")
