from __future__ import annotations

from datetime import datetime

import pytest
from aiogram.types import Chat, Message, User

from tests.yuko.fakes import FakeReply
from tests.yuko.helpers import build_turns, turn
from yuko.domain.turn import ReplyDraft, TurnRequest
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.ops import PostgresOpsRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.commands import CommandService
from yuko.i18n import en, uk
from yuko.services.language import (
    choose_language,
    conversation_language,
    conversation_text,
    detect_language,
    memory_callback_language,
    reference_language,
    screen_callback_language,
)
from yuko.services.privacy import PrivacyService
from yuko.services.turn import normalize_ingest
from yuko.telegram.handlers.commands import _language


def test_language_follows_clear_conversation_then_preference() -> None:
    assert detect_language("привіт, як справи сьогодні") == "uk"
    assert detect_language("hello there, how are you today") == "en"
    assert choose_language("ok", preferred="en", language_code="uk") == "en"
    assert choose_language("ok", preferred=None, language_code="en-US") == "en"
    assert choose_language("ok", preferred=None, language_code=None) == "uk"
    assert choose_language("Melodic Voice", preferred=None, language_code="uk") == "uk"
    assert choose_language("Melvoice", preferred="en", language_code="uk") == "en"
    assert choose_language("Melodic Voice", preferred=None, language_code="en") == "uk"
    assert choose_language("Frieren", preferred=None, language_code="en") == "uk"
    assert (
        choose_language("Юко, що озвучив Melodic Voice", preferred=None, language_code="en")
        == "uk"
    )
    assert choose_language("Latest Melvoice releases", preferred=None, language_code="uk") == "en"
    assert (
        choose_language(
            "Melodic Voice",
            preferred=None,
            language_code="en",
            conversation="uk",
        )
        == "uk"
    )
    assert (
        choose_language(
            "Melodic Voice",
            preferred=None,
            language_code="uk",
            conversation="en",
        )
        == "en"
    )
    assert conversation_language(["Melodic Voice", "Юко, останні релізи Melvoice"]) == "uk"
    assert conversation_language(["What's new in anime?"]) == "en"
    assert choose_language("Yuko, what do you see in this picture?", preferred="uk") == "en"
    assert choose_language("Good morning", preferred="uk", language_code="en") == "en"
    assert choose_language("My Hero Academia", preferred=None, language_code="en") == "uk"
    assert choose_language("Is the Order a Rabbit", preferred=None, language_code="en") == "uk"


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
    # Slash commands default UA in groups and in the direct chat when unset.
    assert choose_language("/help", preferred=None, language_code="en") == "uk"
    assert choose_language("/help", preferred=None, language_code="en", chat_type="private") == "uk"
    assert choose_language("/settings", preferred=None, language_code="en", chat_type="private") == "uk"
    assert choose_language("/memory", preferred=None, language_code="en", chat_type="private") == "uk"
    # Groups: unset preferred_language defaults UA, even if Telegram language_code=en.
    assert (
        choose_language(
            "/news@melvoice_bot", preferred=None, language_code="en", chat_type="supergroup"
        )
        == "uk"
    )
    assert choose_language("/start", preferred=None, language_code="en", chat_type="group") == "uk"
    assert choose_language("/idea", preferred=None, language_code="en", chat_type="supergroup") == "uk"
    assert (
        choose_language("/moderate", preferred=None, language_code="en", chat_type="supergroup")
        == "uk"
    )
    # Explicit saved EN still wins in groups.
    assert (
        choose_language("/news@melvoice_bot", preferred="en", language_code="uk", chat_type="supergroup")
        == "en"
    )
    assert choose_language("/start", preferred="uk", language_code="en", chat_type="supergroup") == "uk"
    # Free-form conversation still detects language over preference.
    assert choose_language("hello there, how are you today", preferred="uk") == "en"


def test_memory_callback_language_keeps_screen_unless_saved_choice() -> None:
    assert memory_callback_language(preferred=None, payload_language="uk") == "uk"
    assert memory_callback_language(preferred=None, payload_language="en") == "en"
    assert memory_callback_language(preferred="en", payload_language="uk") == "en"
    assert memory_callback_language(preferred="uk", payload_language="en") == "uk"
    assert memory_callback_language(preferred=None, payload_language=None) == "uk"
    assert screen_callback_language(preferred=None, payload_language="uk") == "uk"
    assert screen_callback_language(preferred="en", payload_language="uk") == "en"


def test_help_mentions_asking_what_is_on_a_photo() -> None:
    assert "що на цьому фото?" in uk.HELP_PRIVATE
    assert "що на цьому фото?" in uk.HELP_GROUP
    assert "what is in this photo?" in en.HELP_PRIVATE
    assert "what is in this photo?" in en.HELP_GROUP


def test_help_says_memory_buttons_keep_the_screen_language() -> None:
    assert "лишають мову екрана" in uk.HELP_PRIVATE
    assert "звичайним текстом" in uk.HELP_PRIVATE
    assert "Кнопки пам'яті лишають мову екрана" in uk.HELP_GROUP
    assert "звичайним текстом" in uk.HELP_GROUP
    assert "Гаразд." in uk.HELP_GROUP
    assert "без постера, підпису й кнопок" in uk.HELP_GROUP
    assert "keep the screen language" in en.HELP_PRIVATE
    assert "ordinary language" in en.HELP_PRIVATE
    assert "Memory buttons keep the screen language" in en.HELP_GROUP
    assert "ordinary language" in en.HELP_GROUP
    assert "Alright." in en.HELP_GROUP
    assert "no poster, caption, or buttons" in en.HELP_GROUP


def test_help_says_settings_buttons_keep_the_screen_language() -> None:
    assert "Кнопки налаштувань лишають мову екрана" in uk.HELP_PRIVATE
    assert "Кнопки налаштувань лишають мову екрана" in uk.HELP_GROUP
    assert "Settings buttons keep the screen language" in en.HELP_PRIVATE
    assert "Settings buttons keep the screen language" in en.HELP_GROUP


def test_help_says_captionless_media_uses_saved_language() -> None:
    assert "без підпису" in uk.HELP_PRIVATE
    assert "no caption" in en.HELP_PRIVATE
    assert "латинська назва команди чи тайтлу" in uk.HELP_PRIVATE
    assert "Latin team or title name" in en.HELP_PRIVATE
    assert "по одному найновішому за першим додаванням релізу на тайтл" in uk.HELP_PRIVATE
    assert "по одному найновішому за першим додаванням релізу на тайтл" in uk.HELP_GROUP
    assert "one newest first-added episode per title" in en.HELP_PRIVATE
    assert "one newest first-added episode per title" in en.HELP_GROUP
    assert "по одному найновішому релізу української озвучки на тайтл" in uk.HELP_PRIVATE
    assert "по одному найновішому релізу української озвучки на тайтл" in uk.HELP_GROUP
    assert "one newest Ukrainian dub episode per title" in en.HELP_PRIVATE
    assert "one newest Ukrainian dub episode per title" in en.HELP_GROUP
    assert "з прогресом українською" in uk.HELP_PRIVATE
    assert "з прогресом українською" in uk.HELP_GROUP
    assert "progress in the reply language" in en.HELP_PRIVATE
    assert "progress in the reply language" in en.HELP_GROUP
    assert "новини аніме" in uk.HELP_PRIVATE
    assert "новини аніме" in uk.HELP_GROUP
    assert "anime news" in en.HELP_PRIVATE
    assert "anime news" in en.HELP_GROUP


def test_help_says_anime_title_find_is_not_web_search() -> None:
    assert "знайди Фрірен Аніме" in uk.HELP_PRIVATE
    assert "показує картку аніме" in uk.HELP_PRIVATE
    assert "показує картку аніме" in uk.HELP_GROUP
    assert "знайди хороше аніме" in uk.HELP_PRIVATE
    assert "знайди хороше аніме" in uk.HELP_GROUP
    assert "шукаю в інтернеті" in uk.HELP_PRIVATE
    assert "шукаю в інтернеті" in uk.HELP_GROUP
    assert "find Frieren anime" in en.HELP_PRIVATE
    assert "anime card" in en.HELP_PRIVATE
    assert "anime card" in en.HELP_GROUP
    assert "find a good anime" in en.HELP_PRIVATE
    assert "find a good anime" in en.HELP_GROUP
    assert "search the web" in en.HELP_PRIVATE
    assert "search the web" in en.HELP_GROUP


def test_ingest_markers_are_not_conversation_language() -> None:
    assert conversation_text("[photo]") == ""
    assert conversation_text("[sticker]") == ""
    assert conversation_text("[animation] Юко") == "Юко"
    assert conversation_text("[Forwarded from Olya] [photo] що це") == "що це"
    assert conversation_text("[Forwarded from Cafe] Room] [photo]") == ""
    assert conversation_text("[Forwarded from Cafe] Room] [photo] what is in this photo?") == (
        "what is in this photo?"
    )
    assert conversation_text("[Forwarded from Cafe] Room]") == ""
    assert conversation_text("hello there, how are you [photo]") == "hello there, how are you [photo]"
    assert conversation_text("привіт, як справи [sticker] сьогодні") == "привіт, як справи [sticker] сьогодні"
    assert detect_language("[photo]") is None
    assert detect_language("[video]") is None
    assert detect_language("[animation]") is None
    assert detect_language("[sticker]") is None
    assert detect_language("[photo] що на фото?") == "uk"
    assert detect_language("[photo] what is in this photo?") == "en"
    assert detect_language("[animation] Юко") == "uk"
    assert detect_language("[photo] ок") is None


def test_captionless_media_honors_saved_language_and_defaults_ukrainian() -> None:
    assert choose_language("[photo]", preferred="uk", language_code="en") == "uk"
    assert choose_language("[sticker]", preferred="uk", language_code="en") == "uk"
    assert choose_language("[animation] Юко", preferred="uk", language_code="en") == "uk"
    assert choose_language("[video]", preferred="uk", language_code="en") == "uk"
    assert choose_language("[photo]", preferred="en", language_code="uk") == "en"
    assert choose_language("[photo]", preferred=None, language_code="en") == "uk"
    assert choose_language("[sticker]", preferred=None, language_code="en-US") == "uk"
    assert choose_language("[Forwarded from Olya] [photo]", preferred=None, language_code="en") == "uk"
    assert (
        choose_language(
            "[Forwarded from Cafe] Room] [photo]", preferred="uk", language_code="en"
        )
        == "uk"
    )
    assert (
        choose_language("[Forwarded from Cafe] Room] [photo]", preferred=None, language_code="en")
        == "uk"
    )
    assert (
        choose_language(
            "[Forwarded from Cafe] Room] [photo] what is in this photo?",
            preferred="uk",
            language_code="uk",
        )
        == "en"
    )
    assert choose_language("", preferred="en", language_code="uk", unclear=True) == "en"
    assert choose_language("", preferred=None, language_code="en", unclear=True) == "uk"
    assert choose_language("[photo] що на фото?", preferred=None, language_code="en") == "uk"
    assert choose_language("[photo] what is in this photo?", preferred="uk", language_code="uk") == "en"
    assert choose_language("[photo] ок", preferred="uk", language_code="en") == "uk"
    # Clear English conversation still wins over a saved Ukrainian choice.
    assert choose_language("hello there, how are you today", preferred="uk") == "en"
    assert choose_language("hello there, how are you [photo]", preferred="uk") == "en"
    assert choose_language("привіт, як справи [sticker] сьогодні", preferred="en") == "uk"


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
    captionless = TurnRequest(
        chat_id=1,
        user_id=2,
        chat_type="private",
        thread_id=0,
        text="",
        media_marker="[photo]",
    )
    ingested = normalize_ingest(captionless)
    assert ingested == "[photo]"
    assert choose_language(ingested, preferred="uk", language_code="en") == "uk"
    assert choose_language(ingested, preferred=None, language_code="en") == "uk"


@pytest.mark.asyncio
async def test_private_captionless_photo_replies_in_ukrainian(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    await users.set_preferred_language(7, "uk")
    reply = FakeReply(ReplyDraft(text="Бачу чашку.", language="uk"))
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=reply)
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="",
            media_kind="photo",
            media_marker="[photo]",
            media_bytes=b"jpeg-bytes",
            media_bytes_list=(b"jpeg-bytes",),
            media_mime="image/jpeg",
            language_code="en",
        )
    )
    assert result.kind == "reply"
    assert result.language == "uk"
    assert reply.last_deps is not None
    assert reply.last_deps.language == "uk"


@pytest.mark.asyncio
async def test_private_captionless_sticker_defaults_ukrainian_without_saved_language(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    reply = FakeReply(ReplyDraft(text="Гарний стікер.", language="uk"))
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=reply)
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="",
            media_kind="sticker",
            media_marker="[sticker]",
            language_code="en",
        )
    )
    assert result.kind == "reply"
    assert result.language == "uk"


@pytest.mark.asyncio
async def test_english_photo_caption_still_replies_in_english(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    await users.set_preferred_language(7, "uk")
    reply = FakeReply(ReplyDraft(text="A café cup.", language="en"))
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=reply)
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="what is in this photo?",
            media_kind="photo",
            media_marker="[photo]",
            media_bytes=b"jpeg-bytes",
            media_bytes_list=(b"jpeg-bytes",),
            media_mime="image/jpeg",
            language_code="uk",
        )
    )
    assert result.kind == "reply"
    assert result.language == "en"
    assert reply.last_deps is not None
    assert reply.last_deps.language == "en"


@pytest.mark.asyncio
async def test_forwarded_captionless_photo_with_bracket_in_name_stays_ukrainian(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    await users.set_preferred_language(7, "uk")
    reply = FakeReply(ReplyDraft(text="Бачу чашку.", language="uk"))
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=reply)
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="",
            media_kind="photo",
            media_marker="[photo]",
            media_bytes=b"jpeg-bytes",
            media_bytes_list=(b"jpeg-bytes",),
            media_mime="image/jpeg",
            language_code="en",
            forward_label="Forwarded from Cafe] Room",
        )
    )
    assert result.kind == "reply"
    assert result.language == "uk"


@pytest.mark.asyncio
async def test_fallback_keeps_saved_english_on_captionless_photo(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Olya", language_code="uk")
    await users.set_preferred_language(7, "en")
    turns, _reply, _intent, _vibe = await build_turns(sessions)
    language = await turns._fallback_language(
        turn(
            chat_type="private",
            chat_id=7,
            text="",
            media_kind="photo",
            media_marker="[photo]",
            language_code="uk",
        )
    )
    assert language == "en"
    await users.set_preferred_language(7, "uk")
    assert (
        await turns._fallback_language(
            turn(
                chat_type="private",
                chat_id=7,
                text="",
                media_kind="photo",
                media_marker="[photo]",
                language_code="en",
            )
        )
        == "uk"
    )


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


@pytest.mark.asyncio
async def test_group_slash_defaults_ua_when_preferred_unset(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    commands = CommandService(
        users=users,
        privacy=PrivacyService(users),
        menu=PostgresMenuRepository(sessions),
        ops=PostgresOpsRepository(sessions),
        moderation=PostgresModerationRepository(sessions),
    )
    # Live Café case: preferred unset, Telegram language_code=en.
    assert await commands.language_for(7, "/news@melvoice_bot", "en", chat_type="supergroup") == "uk"
    assert await commands.language_for(7, "/start", "en", chat_type="supergroup") == "uk"
    assert await commands.language_for(7, "/idea mb55", "en", chat_type="group") == "uk"
    assert await commands.language_for(7, "/moderate", "en", chat_type="supergroup") == "uk"
    # Direct chat slash commands also default UA when the user has not saved a language.
    assert await commands.language_for(7, "/help", "en", chat_type="private") == "uk"
    assert await commands.language_for(7, "/settings", "en", chat_type="private") == "uk"
    assert await commands.language_for(7, "/memory", "en", chat_type="private") == "uk"
    await users.set_preferred_language(7, "en")
    assert await commands.language_for(7, "/news@melvoice_bot", "uk", chat_type="supergroup") == "en"
    assert await commands.language_for(7, "/help", "uk", chat_type="private") == "en"
    await users.set_preferred_language(7, "uk")
    assert await commands.language_for(7, "/start", "en", chat_type="supergroup") == "uk"
    assert await commands.language_for(7, "/settings", "en", chat_type="private") == "uk"


@pytest.mark.asyncio
async def test_group_command_handler_passes_chat_type_for_ua_default(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    commands = CommandService(
        users=users,
        privacy=PrivacyService(users),
        menu=PostgresMenuRepository(sessions),
        ops=PostgresOpsRepository(sessions),
        moderation=PostgresModerationRepository(sessions),
    )
    cafe = Message(
        message_id=10,
        date=datetime(2026, 12, 19, 11, 53, 0),
        chat=Chat(id=-5530821534, type="supergroup", title="Кафе"),
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code="en"),
        text="/news@melvoice_bot",
    )
    assert await _language(commands, cafe) == "uk"
    dm = Message(
        message_id=11,
        date=datetime(2026, 12, 19, 11, 53, 0),
        chat=Chat(id=7, type="private"),
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code="en"),
        text="/help",
    )
    assert await _language(commands, dm) == "uk"
    await users.set_preferred_language(7, "en")
    assert await _language(commands, cafe) == "en"
    assert await _language(commands, dm) == "en"


def test_reference_pages_default_to_ukrainian() -> None:
    assert reference_language() == "uk"
    assert reference_language(preferred="uk") == "uk"
    assert reference_language(preferred="en") == "en"
    assert reference_language(requested="en") == "en"
    assert reference_language(requested=" EN ", preferred="uk") == "en"
    assert reference_language(requested="uk", preferred="en") == "uk"
    assert reference_language(requested="please", preferred=None) == "uk"
    assert reference_language(requested="please", preferred="en") == "en"


@pytest.mark.asyncio
async def test_command_reference_language_needs_saved_english(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    commands = CommandService(
        users=users,
        privacy=PrivacyService(users),
        menu=PostgresMenuRepository(sessions),
        ops=PostgresOpsRepository(sessions),
        moderation=PostgresModerationRepository(sessions),
    )
    # Telegram language_code=en is not a choice; unknown users get Ukrainian too.
    assert await commands.reference_language(7) == "uk"
    assert await commands.reference_language(404) == "uk"
    assert await commands.reference_language(7, "en") == "en"
    await users.set_preferred_language(7, "en")
    assert await commands.reference_language(7) == "en"
    assert await commands.reference_language(7, "uk") == "uk"
