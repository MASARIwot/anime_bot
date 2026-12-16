from __future__ import annotations

import pytest

from yuko.domain.turn import TurnRequest
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.ops import PostgresOpsRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.commands import CommandService
from yuko.services.language import choose_language, detect_language
from yuko.services.privacy import PrivacyService
from yuko.services.turn import normalize_ingest


def test_language_follows_clear_conversation_then_preference() -> None:
    assert detect_language("привіт, як справи сьогодні") == "uk"
    assert detect_language("hello there, how are you today") == "en"
    assert choose_language("ok", preferred="en", language_code="uk") == "en"
    assert choose_language("ok", preferred=None, language_code="en-US") == "en"
    assert choose_language("ok", preferred=None, language_code=None) == "uk"


def test_slash_commands_use_preferred_not_latin_detect() -> None:
    # Latin command tokens must not override saved UI language (UX-01).
    assert detect_language("/tasks") == "en"
    assert choose_language("/tasks", preferred="uk") == "uk"
    assert choose_language("/tasks", preferred="en") == "en"
    assert choose_language("/tasks@yuko_bot", preferred="uk") == "uk"
    assert choose_language("/news@melvoice_bot", preferred="uk", language_code="en") == "uk"
    assert choose_language("/news@melvoice_bot", preferred=None, language_code=None) == "uk"
    assert choose_language("/language uk", preferred="uk") == "uk"
    assert choose_language("/help", preferred=None, language_code=None) == "uk"
    assert choose_language("/help", preferred=None, language_code="en") == "en"
    # Free-form conversation still detects language over preference.
    assert choose_language("hello there, how are you today", preferred="uk") == "en"


def test_ingest_adds_media_and_forward_markers() -> None:
    request = TurnRequest(
        chat_id=1,
        user_id=2,
        chat_type="private",
        thread_id=0,
        text="що це",
        media_marker="[photo]",
        forward_label="Forwarded from Olya",
    )
    assert normalize_ingest(request) == "[Forwarded from Olya] [photo] що це"
    empty = TurnRequest(chat_id=1, user_id=2, chat_type="private", thread_id=0, text="   ")
    assert normalize_ingest(empty) == ""


@pytest.mark.asyncio
async def test_command_language_for_respects_preferred_on_slash(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    await users.set_preferred_language(7, "uk")
    commands = CommandService(
        users=users,
        privacy=PrivacyService(users),
        menu=PostgresMenuRepository(sessions),
        ops=PostgresOpsRepository(sessions),
        moderation=PostgresModerationRepository(sessions),
    )
    assert await commands.language_for(7, "/tasks", "en") == "uk"
    assert await commands.language_for(7, "/tasks@yuko_bot", "en") == "uk"
    assert await commands.language_for(7, "/news@melvoice_bot", "en") == "uk"
    assert choose_language("/news@melvoice_bot", preferred="uk", language_code="en") == "uk"
    await users.set_preferred_language(7, "en")
    assert await commands.language_for(7, "/tasks", "uk") == "en"
    assert await commands.language_for(7, "/news@melvoice_bot", "uk") == "en"
