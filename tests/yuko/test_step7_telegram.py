from __future__ import annotations

from datetime import datetime

import pytest
from aiogram.types import Chat, Message, User

from yuko.agents.research import ResearchReport
from yuko.domain.view import RichDocument, RichSection, Screen
from yuko.services.rich_docs import anime_document, menu_document, report_document, search_document
from yuko.telegram.command_scopes import admin_commands, group_commands, private_commands, register_command_scopes
from yuko.telegram.delivery import TelegramWatchSender
from yuko.telegram.presenters.keyboards import markup_for
from yuko.telegram.presenters.rich import blocks_for, rich_message_for
from yuko.telegram.presenters.send import send_screen, show_draft, try_ephemeral


def _message(**overrides) -> Message:
    payload = dict(
        message_id=10,
        date=datetime(2026, 12, 11, 12, 0, 0),
        chat=Chat(id=-100, type="supergroup", title="Кафе"),
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code="uk"),
        text="меню",
    )
    payload.update(overrides)
    return Message(**payload)


class FakeBot:
    def __init__(self, *, fail_rich: bool = False, fail_ephemeral: bool = False) -> None:
        self.calls: list[tuple] = []
        self.fail_rich = fail_rich
        self.fail_ephemeral = fail_ephemeral

    async def set_my_commands(self, commands, scope=None, language_code=None) -> None:
        self.calls.append(("commands", tuple(item.command for item in commands), type(scope).__name__, language_code))

    async def set_chat_menu_button(self, menu_button=None) -> None:
        self.calls.append(("menu", type(menu_button).__name__))

    async def send_message(self, chat_id, text, **kwargs):
        if self.fail_ephemeral and kwargs.get("ephemeral_message_parameters") is not None:
            raise RuntimeError("ephemeral unavailable")
        self.calls.append(("message", chat_id, text, kwargs.get("ephemeral_message_parameters")))
        return _message(message_id=0 if kwargs.get("ephemeral_message_parameters") else 55, chat=Chat(id=chat_id, type="supergroup"))

    async def send_rich_message(self, chat_id, rich_message, **kwargs):
        if self.fail_rich:
            raise RuntimeError("rich unavailable")
        self.calls.append(("rich", chat_id, rich_message, kwargs.get("reply_markup")))
        return _message(message_id=56, chat=Chat(id=chat_id, type="supergroup"))

    async def send_message_draft(self, chat_id, draft_id, text=None, **kwargs):
        self.calls.append(("draft", chat_id, draft_id, text))
        return True


@pytest.mark.asyncio
async def test_command_scopes_cover_languages_and_tasks() -> None:
    bot = FakeBot()
    await register_command_scopes(  # type: ignore[arg-type]
        bot, admin_ids=[1001], maintenance_chat_id=-2002
    )
    scopes = [call for call in bot.calls if call[0] == "commands"]
    assert any(call[2] == "BotCommandScopeAllPrivateChats" and call[3] == "uk" for call in scopes)
    assert any(call[2] == "BotCommandScopeAllGroupChats" and call[3] == "en" for call in scopes)
    assert any(call[2] == "BotCommandScopeAllChatAdministrators" and call[3] == "uk" for call in scopes)
    assert any(call[2] == "BotCommandScopeChat" for call in scopes)
    assert any(call[2] == "BotCommandScopeChatMember" for call in scopes)
    assert "tasks" in {item.command for item in private_commands("en")}
    assert "tasks" in {item.command for item in group_commands("uk")}
    assert "moderate" in {item.command for item in group_commands("uk")}
    assert any(item.command == "memory" and item.is_ephemeral for item in group_commands("en"))
    assert "menu_add" in {item.command for item in admin_commands("uk")}
    uk_admin = {item.command: item.description for item in admin_commands("uk")}
    en_admin = {item.command: item.description for item in admin_commands("en")}
    assert uk_admin["stats"] == "Статистика (maintenance)"
    assert uk_admin["docs"] == "Документація"
    assert en_admin["stats"] == "Stats (maintenance)"
    assert en_admin["docs"] == "Docs"
    assert {item.command: item.description for item in private_commands("uk")}["docs"] == "Документація"
    assert {item.command: item.description for item in private_commands("en")}["docs"] == "Docs"
    assert {item.command: item.description for item in group_commands("uk")}["docs"] == "Документація"
    assert {item.command: item.description for item in group_commands("en")}["docs"] == "Docs"
    assert {item.command: item.description for item in private_commands("uk")}["capabilities"] == "Що вміє бот"
    assert {item.command: item.description for item in private_commands("en")}["capabilities"] == "What the bot can do"
    assert {item.command: item.description for item in group_commands("uk")}["capabilities"] == "Що вміє бот"
    assert {item.command: item.description for item in group_commands("en")}["capabilities"] == "What the bot can do"
    assert {item.command: item.description for item in private_commands("uk")}["taro"] == "Розклад таро"
    assert {item.command: item.description for item in private_commands("en")}["taro"] == "Tarot spread"
    assert {item.command: item.description for item in group_commands("uk")}["taro"] == "Розклад таро"
    assert {item.command: item.description for item in group_commands("en")}["taro"] == "Tarot spread"
    assert any(call[0] == "menu" for call in bot.calls)
    descriptions = {item.description for item in private_commands("uk")}
    assert "Задачі" in descriptions
    assert "Tasks" in {item.description for item in private_commands("en")}


def test_rich_documents_build_blocks_for_structured_screens() -> None:
    menu = menu_document(
        "Меню",
        "Обери",
        [RichSection(heading="Кава", columns=("Назва", "Ціна"), rows=(("Матча", "90"),))],
    )
    search = search_document(
        "Результати",
        [("Matcha", "https://example.test", "Green tea")],
    )
    anime = anime_document("Frieren", "9.1", "A long synopsis " * 20, "Більше", "Trailer: https://example.test")
    report = report_document(ResearchReport(title="News", findings="Something happened", sources=("https://example.test",)))
    for document in (menu, search, anime, report):
        blocks = blocks_for(document)
        assert blocks
        rich = rich_message_for(document)
        assert rich.blocks
        assert rich.html is None
    assert any(getattr(block, "type", "") == "table" or block.__class__.__name__.endswith("Table") for block in blocks_for(menu))


def test_rich_search_and_report_links_use_explicit_url_entities() -> None:
    """skip_entity_detection would leave bare https text dead; use RichTextUrl."""
    from aiogram.types import RichTextUrl

    search = search_document(
        "Результати",
        [
            ("Frieren Wallpapers", "https://wallpaperaccess.com/frieren", "Explore 269 Frieren wallpapers"),
            ("AlphaCoders", "https://wall.alphacoders.com/frieren", ""),
        ],
    )
    blocks = blocks_for(search)
    link_blocks = [
        block
        for block in blocks
        if getattr(block, "text", None) is not None and not isinstance(block.text, str)
    ]
    plain_blocks = [
        block
        for block in blocks
        if isinstance(getattr(block, "text", None), str) and block.text not in {"Результати"}
    ]
    assert len(link_blocks) == 2
    assert isinstance(link_blocks[0].text, RichTextUrl)
    assert link_blocks[0].text.url == "https://wallpaperaccess.com/frieren"
    assert link_blocks[0].text.text == "1. Frieren Wallpapers"
    assert link_blocks[1].text.text == "2. AlphaCoders"
    # Snippet sits under the title; no duplicated bare-URL dump after the list.
    assert [block.text for block in plain_blocks] == ["Explore 269 Frieren wallpapers"]
    assert not any(
        isinstance(getattr(block, "text", None), str)
        and str(block.text).startswith("http")
        for block in blocks
    )

    report = report_document(
        ResearchReport(title="News", findings="Done", sources=("https://example.test/a?x=1&y=2",))
    )
    source_items = []
    for block in blocks_for(report):
        items = getattr(block, "items", None)
        if not items:
            continue
        for item in items:
            for inner in getattr(item, "blocks", ()) or ():
                source_items.append(inner.text)
    assert source_items
    assert isinstance(source_items[0], RichTextUrl)
    assert source_items[0].url == "https://example.test/a?x=1&y=2"

    rich = rich_message_for(search)
    assert rich.skip_entity_detection is True


def test_rich_search_has_no_separate_url_dump() -> None:
    """Plain title list + blue URL block was the messy layout; keep one line per hit."""
    from aiogram.types import InputRichBlockList, RichTextUrl

    search = search_document(
        "Результати для: wallpaper Frieren",
        [
            ("Frieren Wallpapers", "https://wallpaperaccess.com/frieren", "HD pack"),
            ("Wallpaper Cave", "https://wallpapercave.com/frieren", "Desktop backgrounds"),
        ],
    )
    blocks = blocks_for(search)
    assert not any(isinstance(block, InputRichBlockList) for block in blocks)
    urls = [
        block.text.url
        for block in blocks
        if isinstance(getattr(block, "text", None), RichTextUrl)
    ]
    assert urls == [
        "https://wallpaperaccess.com/frieren",
        "https://wallpapercave.com/frieren",
    ]
    labels = [
        block.text.text
        for block in blocks
        if isinstance(getattr(block, "text", None), RichTextUrl)
    ]
    assert labels == ["1. Frieren Wallpapers", "2. Wallpaper Cave"]


@pytest.mark.asyncio
async def test_rich_screen_falls_back_to_escaped_html() -> None:
    document = RichDocument(kind="menu", title="Menu", sections=(RichSection(items=("Tea",)),))
    screen = Screen(text="<b>Menu</b>\nTea &amp; cake", html=True, rich=document)
    sent_html: list[str] = []

    class Sink:
        def __init__(self) -> None:
            self.bot = FakeBot(fail_rich=True)
            self.chat = Chat(id=-100, type="supergroup")
            self.is_topic_message = False
            self.message_thread_id = None

        async def answer(self, text, **kwargs):
            sent_html.append(text)
            return _message(message_id=3, text=text)

        async def edit_text(self, *args, **kwargs):
            return None

    sent = await send_screen(Sink(), screen)  # type: ignore[arg-type]
    assert sent is not None
    assert sent_html == ["<b>Menu</b>\nTea &amp; cake"]
    assert Sink  # fallback used escaped HTML already prepared by the service

    class OkSink(Sink):
        def __init__(self) -> None:
            super().__init__()
            self.bot = FakeBot()

    ok = OkSink()
    await send_screen(ok, screen)  # type: ignore[arg-type]
    assert any(call[0] == "rich" for call in ok.bot.calls)
    assert sent_html == ["<b>Menu</b>\nTea &amp; cake"]


@pytest.mark.asyncio
async def test_ephemeral_send_uses_receiver_and_returns_none_on_failure() -> None:
    bot = FakeBot()
    sent = await try_ephemeral(
        bot,  # type: ignore[arg-type]
        chat_id=-100,
        user_id=7,
        text="private facts",
        markup=None,
        thread_id=None,
    )
    assert sent is not None
    params = bot.calls[-1][3]
    assert params is not None
    assert params.receiver_user_id == 7

    failed = FakeBot(fail_ephemeral=True)
    missing = await try_ephemeral(
        failed,  # type: ignore[arg-type]
        chat_id=-100,
        user_id=7,
        text="private facts",
        markup=None,
        thread_id=None,
    )
    assert missing is None
    assert failed.calls == []


@pytest.mark.asyncio
async def test_draft_preview_uses_nonzero_id() -> None:
    bot = FakeBot()
    await show_draft(bot, 42, 0, "")  # type: ignore[arg-type]
    assert bot.calls == [("draft", 42, 1, None)]
    await show_draft(bot, 42, 10, "long answer")  # type: ignore[arg-type]
    assert bot.calls[-1] == ("draft", 42, 10, "long answer")


def test_inline_force_reply_and_button_style() -> None:
    from yuko.domain.view import Button

    screen = Screen(
        text="ask",
        rows=((Button(text="Так", callback_data="cb:1:yes", style="primary"),),),
        force_reply=True,
    )
    markup = markup_for(screen)
    assert markup is not None
    assert markup.force_reply is True
    assert markup.inline_keyboard[0][0].style == "primary"


@pytest.mark.asyncio
async def test_watch_report_uses_rich_message_then_html() -> None:
    bot = FakeBot()
    sender = TelegramWatchSender(bot)  # type: ignore[arg-type]
    document = report_document(ResearchReport(title="Run", findings="Done", sources=("https://example.test",)))
    message_id = await sender.send_report(-100, 0, "<b>Run</b>", document)
    assert message_id == 56
    assert bot.calls[0][0] == "rich"

    fallback = FakeBot(fail_rich=True)
    sender = TelegramWatchSender(fallback)  # type: ignore[arg-type]
    message_id = await sender.send_report(-100, 4, "<b>Run</b>", document)
    assert message_id == 55
    assert fallback.calls[0][0] == "message"
    assert fallback.calls[0][2] == "<b>Run</b>"
