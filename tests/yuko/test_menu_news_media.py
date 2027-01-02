from __future__ import annotations

import inspect
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

import pytest
from aiogram.types import (
    Chat,
    Document,
    ExternalReplyInfo,
    Message,
    MessageEntity,
    MessageOriginUser,
    PhotoSize,
    User,
    Video,
)

from tests.yuko.fakes import FakeAnime, FakeIntent, FakeReply, FakeTranslator, FakeWeb
from tests.yuko.helpers import build_turns, turn
from yuko.agents.translate import PassthroughTranslator
from yuko.domain.turn import Mention, ReplyDraft
from yuko.integrations import media as media_module
from yuko.integrations.media import (
    MAX_VIDEO_DURATION_SECONDS,
    MAX_VIDEO_SIZE_BYTES,
    download_telegram_file,
    extract_keyframes_from_bytes,
    keyframe_timestamps,
    within_video_limits,
)
from yuko.services.turn import wants_media_analysis, wants_nearby_media
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.ops import PostgresOpsRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.callbacks import CallbackService
from yuko.services.commands import CommandService
from yuko.services.memory import MemoryService
from yuko.services.menu import MenuService
from yuko.services.picker import AnimePickerService
from yuko.services.privacy import PrivacyService
from yuko.telegram.context import BotIdentity, apply_prepared_media, turn_request_from_message
from yuko.telegram.media import PreparedMedia, prepare_media
from yuko.telegram.presenters.escaping import escape_html


def _menu(sessions, settings) -> MenuService:
    return MenuService(PostgresMenuRepository(sessions), PostgresPendingActionRepository(sessions), settings)


def _picker(sessions, translator=None, anime=None, melvoice_channel=None) -> AnimePickerService:
    return AnimePickerService(
        PostgresPendingActionRepository(sessions),
        anime or FakeAnime(),
        translator or FakeTranslator(),
        PostgresMessageRepository(sessions),
        melvoice_channel=melvoice_channel,
    )


def _callbacks(sessions, settings, picker=None, menu=None) -> CallbackService:
    users = PostgresUserRepository(sessions)
    pending = PostgresPendingActionRepository(sessions)
    return CallbackService(
        pending,
        MemoryService(
            __import__("yuko.repositories.facts", fromlist=["PostgresFactRepository"]).PostgresFactRepository(sessions),
            pending,
        ),
        PrivacyService(users),
        users,
        menu=menu or _menu(sessions, settings),
        picker=picker or _picker(sessions),
    )


@pytest.mark.asyncio
async def test_menu_board_escapes_item_text(sessions, settings) -> None:
    menu = PostgresMenuRepository(sessions)
    await menu.upsert(section="coffee", name="<b>Latte</b>", price="10 & up", description="a & b")
    screen = await _menu(sessions, settings).board("en", -100)
    assert "&lt;b&gt;Latte&lt;/b&gt;" in screen.text
    assert "<b>Latte</b>" not in screen.text
    assert "10 &amp; up" in screen.text
    assert "a &amp; b" in screen.text
    assert screen.rows
    for row in screen.rows:
        for button in row:
            assert button.callback_data is not None
            assert len(button.callback_data.encode("utf-8")) <= 64
            assert button.callback_data.startswith("cb:")


@pytest.mark.asyncio
async def test_menu_section_button_opens_one_section(sessions, settings) -> None:
    menu = PostgresMenuRepository(sessions)
    await menu.upsert(section="coffee", name="Espresso", price="50", description="shot")
    await menu.upsert(section="tea", name="Sencha", price="70", description="green")
    board = _menu(sessions, settings)
    screen = await board.board("en", -100)
    coffee = next(
        button
        for row in screen.rows
        for button in row
        if button.text == "Coffee"
    )
    outcome = await _callbacks(sessions, settings, menu=board).handle(coffee.callback_data, 7, chat_id=-100)
    assert outcome.edit is not None
    assert "Espresso" in outcome.edit.text
    assert "Sencha" not in outcome.edit.text


@pytest.mark.asyncio
async def test_admin_price_updates_one_section_only(sessions, settings) -> None:
    menu = PostgresMenuRepository(sessions)
    await menu.upsert(section="coffee", name="Espresso", price="50", description="shot")
    await menu.upsert(section="tea", name="Espresso", price="40", description="tea shot")
    board = _menu(sessions, settings)
    reply = await board.admin_price(1001, "coffee | Espresso | 55", "en")
    assert reply is not None and "55" in reply
    tea = await menu.get("tea", "Espresso")
    coffee = await menu.get("coffee", "Espresso")
    assert tea is not None and tea.price == "40"
    assert coffee is not None and coffee.price == "55"


@pytest.mark.asyncio
async def test_admin_name_only_price_refuses_ambiguous_name(sessions, settings) -> None:
    menu = PostgresMenuRepository(sessions)
    await menu.upsert(section="coffee", name="Espresso", price="50", description="shot")
    await menu.upsert(section="tea", name="Espresso", price="40", description="tea shot")
    reply = await _menu(sessions, settings).admin_price(1001, "Espresso | 60", "en")
    assert reply is not None and "more than one" in reply
    assert (await menu.get("coffee", "Espresso")).price == "50"


@pytest.mark.asyncio
async def test_non_admin_menu_edit_is_ignored(sessions, settings) -> None:
    board = _menu(sessions, settings)
    assert await board.admin_add(7, "coffee | Hidden | 1 | no", "en") is None
    assert await board.admin_remove(7, "coffee | Hidden", "en") is None
    assert await board.admin_price(7, "coffee | Hidden | 2", "en") is None
    assert await board.admin_show(7, "en") is None
    assert await PostgresMenuRepository(sessions).get("coffee", "Hidden") is None


@pytest.mark.asyncio
async def test_admin_can_add_and_remove_menu_item(sessions, settings) -> None:
    board = _menu(sessions, settings)
    added = await board.admin_add(1002, "cold | <Iced> | 90 | chilled", "en")
    assert added is not None and "&lt;Iced&gt;" in added
    stored = await PostgresMenuRepository(sessions).get("cold", "<Iced>")
    assert stored is not None and stored.price == "90"
    removed = await board.admin_remove(1002, "cold | <Iced>", "en")
    assert removed is not None
    assert await PostgresMenuRepository(sessions).get("cold", "<Iced>") is None
    bad = await board.admin_add(1002, "dessert | Cake | 10 | sweet", "en")
    assert bad is not None and "coffee" in bad


@pytest.mark.asyncio
async def test_news_picker_snapshot_survives_a_new_service(sessions, settings) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    await users.upsert(user_id=8, first_name="Марко", language_code="en")
    await users.set_preferred_language(8, "en")
    translator = FakeTranslator()
    screen = await _picker(sessions, translator).news_screen("uk", -100)
    assert screen.rows
    assert "Аніме цього сезону" in screen.text
    assert "Обери, що тебе цікавить" in screen.text
    assert "Останні релізи Melodic Voice" not in screen.text
    token_data = screen.rows[0][0].callback_data
    assert token_data is not None
    stored = await PostgresPendingActionRepository(sessions).get(token_data.split(":")[1])
    assert stored is not None
    assert stored.owner_user_id is None
    assert stored.payload["show"]["title"] == "Frieren"
    assert stored.payload["show"]["image_url"]

    restarted = _callbacks(sessions, settings, picker=_picker(sessions, translator))
    # Café-style: board language from payload wins (like /menu), edit in place — no new posts.
    outcome = await restarted.handle(token_data, 8, chat_id=-100, language_code="en")
    assert outcome.edit is not None
    assert outcome.photo_url is None
    assert outcome.post is None
    assert outcome.follow_up is None
    assert "Frieren" in outcome.edit.text
    assert "переклад:" in outcome.edit.text
    assert "Постер:" in outcome.edit.text
    assert outcome.edit.rows and outcome.edit.rows[0][0].text == "Усі новини"
    assert translator.calls == 1
    lines = await PostgresMessageRepository(sessions).recent_in_thread(-100, 0)
    assert any("Frieren" in row.content for row in lines)

    again = await restarted.handle(token_data, 7, chat_id=-100, language_code="uk")
    assert again.edit is not None
    assert again.photo_url is None
    assert again.post is None
    assert "переклад:" in again.edit.text
    assert translator.calls == 2


class _NewsAnime(FakeAnime):
    async def latest_team_releases(self, limit: int = 8) -> list[dict]:
        return [
            {
                "title": "Тестовий тайтл",
                "title_ukrainian": "Тестовий тайтл",
                "kind": "dub",
                "episode": 4,
                "added_at": "2026-12-14T22:46:30Z",
                "url": "https://mikai.me/anime/11-test-title",
                "team": "Melvoice",
            }
        ]


class _NewsChannel:
    async def attach(self, rows: list[dict]) -> list[dict]:
        linked = []
        for row in rows:
            item = dict(row)
            item["telegram_url"] = "https://t.me/melvoice/4193"
            item["video_url"] = "https://t.me/melvoice/4193"
            linked.append(item)
        return linked


@pytest.mark.asyncio
async def test_news_screen_appends_latest_melvoice_releases(sessions) -> None:
    screen = await _picker(
        sessions,
        anime=_NewsAnime(),
        melvoice_channel=_NewsChannel(),
    ).news_screen("uk", -100)
    assert "Аніме цього сезону" in screen.text
    assert "<b>Останні релізи Melodic Voice</b>" in screen.text
    assert "4 серії" in screen.text
    assert 'href="https://t.me/melvoice/4193"' in screen.text
    assert "Дивитися в Telegram" in screen.text
    assert 'href="https://mikai.me/anime/11-test-title"' in screen.text
    assert "\nhttps://" not in screen.text
    assert screen.disable_preview is True
    assert screen.rich is not None
    assert any(section.heading == "Останні релізи Melodic Voice" for section in screen.rich.sections)
    assert any(section.releases for section in screen.rich.sections)


@pytest.mark.asyncio
async def test_news_screen_keeps_airing_when_melvoice_lookup_fails(sessions) -> None:
    class _Broken(_NewsAnime):
        async def latest_team_releases(self, limit: int = 8) -> list[dict]:
            raise RuntimeError("melvoice ranking unavailable")

    screen = await _picker(sessions, anime=_Broken()).news_screen("uk", -100)
    assert "Аніме цього сезону" in screen.text
    assert screen.rows and screen.rows[0][0].text == "Frieren"
    assert "Останні релізи Melodic Voice" not in screen.text


@pytest.mark.asyncio
async def test_news_pick_edits_same_message_and_back_returns_board(sessions, settings) -> None:
    translator = FakeTranslator()
    picker = _picker(sessions, translator)
    screen = await picker.news_screen("uk", -100)
    pick = screen.rows[0][0].callback_data
    callbacks = _callbacks(sessions, settings, picker=picker)

    detail = await callbacks.handle(pick, 7, chat_id=-100, language_code="en")
    assert detail.edit is not None
    assert detail.photo_url is None
    assert detail.post is None
    assert detail.follow_up is None
    back = detail.edit.rows[0][0].callback_data
    assert back is not None

    home = await callbacks.handle(back, 7, chat_id=-100, language_code="en")
    assert home.edit is not None
    assert home.photo_url is None
    assert home.post is None
    assert "Аніме цього сезону" in home.edit.text
    assert "Обери, що тебе цікавить" in home.edit.text
    assert home.edit.rows


@pytest.mark.asyncio
async def test_expired_anime_pick_is_rejected(sessions, settings) -> None:
    pending = PostgresPendingActionRepository(sessions)
    action = await pending.add(
        kind="pick",
        chat_id=-100,
        owner_user_id=None,
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        payload={"show": {"title": "Old", "synopsis": "gone"}, "language": "uk"},
    )
    outcome = await _callbacks(sessions, settings).handle(f"cb:{action.id}:pick", 7, chat_id=-100)
    assert outcome.alert is True
    assert outcome.photo_url is None
    assert outcome.edit is None


@pytest.mark.asyncio
async def test_pick_from_another_chat_is_rejected(sessions, settings) -> None:
    screen = await _picker(sessions).news_screen("en", -100)
    outcome = await _callbacks(sessions, settings).handle(
        screen.rows[0][0].callback_data, 7, chat_id=-200
    )
    assert outcome.alert is True


@pytest.mark.asyncio
async def test_search_escapes_result_html(sessions) -> None:
    class HtmlWeb(FakeWeb):
        async def results(self, query: str, limit: int = 5) -> list[dict[str, str]]:
            return [{"title": "<b>Hit</b>", "snippet": "a & b", "url": "https://example.test/?q=1&x=2"}]

    users = PostgresUserRepository(sessions)
    commands = CommandService(
        users=users,
        privacy=PrivacyService(users),
        menu=PostgresMenuRepository(sessions),
        ops=PostgresOpsRepository(sessions),
        moderation=PostgresModerationRepository(sessions),
        anime=FakeAnime(),
        web=HtmlWeb(),
    )
    text = await commands.search("<script>", "en")
    assert "&lt;script&gt;" in text
    assert "&lt;b&gt;Hit&lt;/b&gt;" in text
    assert "a &amp; b" in text
    assert "<script>" not in text
    assert "<b>Hit</b>" not in text
    assert '<a href="https://example.test/?q=1&amp;x=2"><b>1. &lt;b&gt;Hit&lt;/b&gt;</b></a>' in text
    assert text.count("https://example.test") == 1


def test_video_limits_and_keyframe_count() -> None:
    assert within_video_limits(1_000_000, 10)
    assert not within_video_limits(MAX_VIDEO_SIZE_BYTES + 1, 10)
    assert not within_video_limits(1_000_000, MAX_VIDEO_DURATION_SECONDS + 1)
    assert within_video_limits(None, None)
    stamps = keyframe_timestamps(10)
    assert len(stamps) == 4
    assert stamps == sorted(stamps)


def test_media_download_does_not_build_a_token_url() -> None:
    source = inspect.getsource(media_module)
    assert "api.telegram.org" not in source
    assert "bot_token" not in source
    assert "BOT_TOKEN" not in source


def test_rewrite_reads_environment_only_in_the_config_loader() -> None:
    root = Path(__file__).resolve().parents[2] / "yuko"
    for path in root.rglob("*.py"):
        if path.name == "settings.py":
            continue
        text = path.read_text(encoding="utf-8")
        assert "os.environ" not in text, path
        assert "getenv(" not in text, path
        assert "os.getenv" not in text, path


@pytest.mark.asyncio
async def test_photo_bytes_reach_the_reply_model(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    reply = FakeReply(ReplyDraft(text="Бачу чашку.", language="uk"))
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=reply)
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="що на фото?",
            media_kind="photo",
            media_marker="[photo]",
            media_bytes=b"jpeg-bytes",
            media_bytes_list=(b"jpeg-bytes",),
            media_mime="image/jpeg",
        )
    )
    assert result.kind == "reply"
    assert reply.last_images == (b"jpeg-bytes",)
    assert "Analyze the image" in reply.last_user_text


@pytest.mark.asyncio
async def test_photo_question_without_media_does_not_claim_a_failed_load(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    reply = FakeReply(ReplyDraft(text="На цьому ході я картинки не бачу.", language="uk"))
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        reply=reply,
        intent=FakeIntent(intent="vision"),
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, що на цьому фото?")
    )
    assert result.kind == "reply"
    assert reply.last_images == ()
    assert "picture was unavailable" not in reply.last_user_text
    assert "Analyze the image" not in reply.last_user_text
    assert "No image is attached to this turn" in reply.last_user_text
    assert "invent what a picture shows" in reply.last_system


@pytest.mark.asyncio
async def test_failed_photo_load_still_says_the_picture_was_unavailable(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    reply = FakeReply(ReplyDraft(text="Картинку зараз не видно.", language="uk"))
    turns, reply, intent, _vibe = await build_turns(sessions, reply=reply)
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="що на фото?",
            media_kind="photo",
            media_marker="[photo]",
        )
    )
    assert result.kind == "reply"
    assert intent.calls == 0
    assert reply.last_images == ()
    assert "picture was unavailable" in reply.last_user_text
    assert "No image is attached to this turn" not in reply.last_user_text


@pytest.mark.asyncio
async def test_failed_photo_without_a_vision_caption_still_says_unavailable(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    reply = FakeReply(ReplyDraft(text="Картинку зараз не видно.", language="uk"))
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=reply)
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="Юко, привіт",
            media_kind="photo",
            media_marker="[photo]",
        )
    )
    assert result.kind == "reply"
    assert reply.last_images == ()
    assert "picture was unavailable" in reply.last_user_text
    assert "No image is attached to this turn" not in reply.last_user_text


@pytest.mark.asyncio
async def test_video_keyframes_reach_the_reply_model(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    reply = FakeReply(ReplyDraft(text="Бачу кадри.", language="uk"))
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=reply)
    frames = (b"f1", b"f2", b"f3", b"f4")
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="що на відео?",
            media_kind="video",
            media_marker="[video]",
            media_bytes=frames[0],
            media_bytes_list=frames,
            media_mime="image/jpeg",
        )
    )
    assert result.kind == "reply"
    assert reply.last_images == frames
    assert "Analyze the frames" in reply.last_user_text


@pytest.mark.asyncio
async def test_airing_reply_keeps_picker_buttons(sessions) -> None:
    from tests.yuko.fakes import FakeIntent

    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        reply=FakeReply(ReplyDraft(text="Зараз виходить Frieren.", language="uk")),
        intent=FakeIntent("anime_airing"),
    )
    turns._picker = _picker(sessions, PassthroughTranslator())
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="що зараз виходить?"))
    assert result.screen is not None
    assert result.screen.rows
    assert result.screen.rows[0][0].text == "Frieren"


class FakeDownloadBot:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.calls: list[str] = []

    async def download(self, file_id: str) -> BytesIO:
        self.calls.append(file_id)
        return BytesIO(self.payload)


def _photo_message(**overrides) -> Message:
    payload = dict(
        message_id=10,
        date=datetime(2026, 12, 11, 12, 0, 0),
        chat=Chat(id=-100, type="supergroup", title="Кафе"),
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code="uk"),
        caption="що на фото?",
        photo=[
            PhotoSize(file_id="small", file_unique_id="s", width=10, height=10, file_size=4),
            PhotoSize(file_id="large", file_unique_id="l", width=80, height=80, file_size=12),
        ],
    )
    payload.update(overrides)
    return Message(**payload)


@pytest.mark.asyncio
async def test_prepare_media_downloads_the_largest_photo() -> None:
    bot = FakeDownloadBot(b"photo-bytes")
    prepared = await prepare_media(bot, _photo_message())
    assert prepared.kind == "photo"
    assert prepared.frames == (b"photo-bytes",)
    assert bot.calls == ["large"]
    request = apply_prepared_media(
        turn_request_from_message(_photo_message(), bot=BotIdentity(id=99, username="yuko_bot")),
        prepared,
    )
    assert request.media_kind == "photo"
    assert request.media_bytes_list == (b"photo-bytes",)


@pytest.mark.asyncio
async def test_prepare_media_skips_an_oversized_video() -> None:
    bot = FakeDownloadBot(b"video")
    message = Message(
        message_id=11,
        date=datetime(2026, 12, 11, 12, 0, 0),
        chat=Chat(id=-100, type="supergroup", title="Кафе"),
        from_user=User(id=7, is_bot=False, first_name="Оля"),
        caption="що на відео?",
        video=Video(
            file_id="clip",
            file_unique_id="clip",
            width=10,
            height=10,
            duration=10,
            file_size=MAX_VIDEO_SIZE_BYTES + 1,
        ),
    )
    prepared = await prepare_media(bot, message)
    assert prepared.kind == "video"
    assert prepared.frames == ()
    assert bot.calls == []


@pytest.mark.asyncio
async def test_prepare_media_reads_a_replied_photo() -> None:
    bot = FakeDownloadBot(b"replied")
    replied = _photo_message(message_id=3, caption=None)
    message = Message(
        message_id=12,
        date=datetime(2026, 12, 11, 12, 0, 0),
        chat=Chat(id=-100, type="supergroup", title="Кафе"),
        from_user=User(id=7, is_bot=False, first_name="Оля"),
        text="що це?",
        reply_to_message=replied,
    )
    prepared = await prepare_media(bot, message)
    assert prepared.frames == (b"replied",)


@pytest.mark.asyncio
async def test_prepare_media_reads_replied_image_document() -> None:
    bot = FakeDownloadBot(b"doc-img")
    replied = Message(
        message_id=3,
        date=datetime(2026, 12, 11, 12, 0, 0),
        chat=Chat(id=-100, type="supergroup", title="Кафе"),
        from_user=User(id=8, is_bot=False, first_name="Пост"),
        document=Document(
            file_id="doc-png",
            file_unique_id="doc-png",
            file_name="shot.png",
            mime_type="image/png",
            file_size=12,
        ),
    )
    message = Message(
        message_id=12,
        date=datetime(2026, 12, 11, 12, 0, 0),
        chat=Chat(id=-100, type="supergroup", title="Кафе"),
        from_user=User(id=7, is_bot=False, first_name="Оля"),
        text="@yuko_bot глянь",
        entities=[MessageEntity(type="mention", offset=0, length=9)],
        reply_to_message=replied,
    )
    prepared = await prepare_media(bot, message)
    assert prepared.kind == "photo"
    assert prepared.mime == "image/png"
    assert prepared.frames == (b"doc-img",)
    assert bot.calls == ["doc-png"]


@pytest.mark.asyncio
async def test_prepare_media_reads_external_reply_photo() -> None:
    bot = FakeDownloadBot(b"external")
    origin_user = User(id=8, is_bot=False, first_name="Пост")
    message = Message(
        message_id=12,
        date=datetime(2026, 12, 11, 12, 0, 0),
        chat=Chat(id=-100, type="supergroup", title="Кафе"),
        from_user=User(id=7, is_bot=False, first_name="Оля"),
        text="@yuko_bot що це?",
        entities=[MessageEntity(type="mention", offset=0, length=9)],
        external_reply=ExternalReplyInfo(
            origin=MessageOriginUser(type="user", date=datetime(2026, 12, 11, 11, 0, 0), sender_user=origin_user),
            photo=[
                PhotoSize(file_id="ext-small", file_unique_id="es", width=10, height=10, file_size=4),
                PhotoSize(file_id="ext-large", file_unique_id="el", width=80, height=80, file_size=12),
            ],
        ),
    )
    prepared = await prepare_media(bot, message)
    assert prepared.frames == (b"external",)
    assert bot.calls == ["ext-large"]


@pytest.mark.asyncio
async def test_reply_to_photo_with_mention_reaches_vision(sessions) -> None:
    """Live bug: tag Yuko on a post that already has a picture → model must get bytes."""
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Олександр")
    bot = FakeDownloadBot(b"post-photo")
    replied = _photo_message(message_id=3, caption="скрін з аніме")
    message = Message(
        message_id=42,
        date=datetime(2026, 12, 16, 22, 0, 0),
        chat=Chat(id=-100, type="supergroup", title="Кафе"),
        from_user=User(id=7, is_bot=False, first_name="Олександр", language_code="uk"),
        text="@yuko_bot глянь будь ласка",
        entities=[MessageEntity(type="mention", offset=0, length=9)],
        reply_to_message=replied,
    )
    prepared = await prepare_media(bot, message)
    request = apply_prepared_media(
        turn_request_from_message(message, bot=BotIdentity(id=99, username="yuko_bot")),
        prepared,
    )
    assert request.media_kind == "photo"
    assert request.media_bytes == b"post-photo"
    assert request.media_bytes_list == (b"post-photo",)
    assert request.media_marker == "[photo]"
    assert request.mentions == (Mention(username="yuko_bot"),)
    assert request.reply_text.startswith("[photo]")

    # No exact VISION_HINTS phrase — bytes alone must still force vision.
    assert wants_media_analysis(request.text, request.media_kind, has_bytes=True)

    reply = FakeReply(ReplyDraft(text="На скріні персонаж з аніме.", language="uk"))
    turns, reply, intent, _vibe = await build_turns(
        sessions,
        reply=reply,
        intent=FakeIntent(intent="none"),
    )
    result = await turns.handle(request)
    assert result.kind == "reply"
    assert intent.calls == 0
    assert reply.last_images == (b"post-photo",)
    assert "Analyze the image" in reply.last_user_text


def test_wants_media_analysis_with_bytes_even_without_hint() -> None:
    assert wants_media_analysis("@yuko_bot глянь", "photo", has_bytes=True)
    assert not wants_media_analysis("@yuko_bot глянь", "photo", has_bytes=False)
    assert wants_media_analysis("Юко це ти", "photo", has_bytes=False)
    assert wants_media_analysis("на фото ти", "photo", has_bytes=False)


def test_identity_only_lines_do_not_reload_nearby_media() -> None:
    assert wants_nearby_media("Юко це ти") is False
    assert wants_nearby_media("Юко, це ти?") is False
    assert wants_nearby_media("це тиждень") is False
    assert wants_nearby_media("Юко, ти це бачила?") is False
    assert wants_nearby_media("Yuko is this you") is False
    assert wants_nearby_media("Yuko, is that you?") is False
    assert wants_nearby_media("Юко це ти, ти фотограф?") is False
    assert wants_nearby_media("Yuko, is this you, photographer?") is False
    assert wants_nearby_media("Юко, що церемонія?") is False
    assert wants_nearby_media("what is in this photoshoot?") is False
    assert wants_nearby_media("Юко, як справи?") is False
    assert wants_nearby_media("Юко, що нового?") is False
    assert wants_nearby_media("що на столі фото немає") is False
    assert wants_nearby_media("опиши церемонію фото пізніше") is False


def test_explicit_media_asks_still_reload_nearby_media() -> None:
    assert wants_nearby_media("Юко, що на фото?") is True
    assert wants_nearby_media("на фото ти") is True
    assert wants_nearby_media("Юко, це ти на фото?") is True
    assert wants_nearby_media("ти на фотографії?") is True
    assert wants_nearby_media("що на фотографії?") is True
    assert wants_nearby_media("Юко, це ти на скріншоті?") is True
    assert wants_nearby_media("Юко це ти на цьому зображенні?") is True
    assert wants_nearby_media("Юко, це ти на кліпі?") is True
    assert wants_nearby_media("Yuko, is this you in the photo?") is True
    assert wants_nearby_media("Yuko, is this you in these photos?") is True
    assert wants_nearby_media("what is in this photo") is True
    assert wants_nearby_media("Юко, що на цьому фото?") is True
    assert wants_nearby_media("що на цьому фотографії?") is True
    assert wants_nearby_media("що на цій картинці?") is True
    assert wants_nearby_media("опиши це фото") is True
    assert wants_nearby_media("що на оцьому фото?") is True
    assert wants_nearby_media("що на ці фото?") is True
    assert wants_nearby_media("опиши цю фотографію") is True
    assert wants_nearby_media("що на оцю фотографію?") is True
    assert wants_nearby_media("що на отому фото?") is True
    assert wants_nearby_media("що на цім фото?") is True
    assert wants_nearby_media("що на тім фото?") is True
    assert wants_nearby_media("що на оцім фото?") is True
    assert wants_nearby_media("що на отім фото?") is True
    assert wants_nearby_media("what is in this photo?") is True


@pytest.mark.asyncio
async def test_recent_media_cache_stores_nearby_photo_without_downloading() -> None:
    from yuko.telegram.media import MessageMedia, recent_media_cache

    cache = recent_media_cache()
    cache.clear()
    bot = FakeDownloadBot(b"near")
    media = MessageMedia(bot, _photo_message(chat=Chat(id=-5530821534, type="supergroup")))
    cache.remember(-5530821534, media)
    assert cache.get(-5530821534) is media
    assert cache.get(-1) is None
    assert bot.calls == []

    first = await media.load()
    second = await media.load()
    assert first.frames == (b"near",)
    assert second is first
    assert bot.calls == ["large"]


def test_recent_media_cache_ignores_messages_without_media() -> None:
    from yuko.telegram.media import MessageMedia, recent_media_cache

    cache = recent_media_cache()
    cache.clear()
    plain = _photo_message(photo=None, caption=None, text="просто текст")
    cache.remember(-100, MessageMedia(FakeDownloadBot(b""), plain))
    assert cache.get(-100) is None


@pytest.mark.asyncio
async def test_download_helper_returns_bytes() -> None:
    data = await download_telegram_file(FakeDownloadBot(b"abc"), "file")
    assert data == b"abc"


@pytest.mark.asyncio
async def test_ffmpeg_extracts_jpeg_keyframes(tmp_path) -> None:
    import shutil
    import subprocess

    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not installed")
    clip = tmp_path / "clip.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=64x64:d=2",
            "-pix_fmt",
            "yuv420p",
            str(clip),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    frames = await extract_keyframes_from_bytes(clip.read_bytes(), 2)
    assert frames is not None
    assert 1 <= len(frames) <= 4
    assert frames[0].startswith(b"\xff\xd8")


def test_escape_helper_still_escapes_markup() -> None:
    assert escape_html("<i>x</i>") == "&lt;i&gt;x&lt;/i&gt;"
    assert PreparedMedia().kind is None
