"""Public command menus stay public; staff commands stay with ADMIN_IDS."""

from __future__ import annotations

import pytest

from yuko.i18n import en, uk
from yuko.services.commands import CommandService
from yuko.telegram.command_scopes import group_commands, private_commands, register_command_scopes

STAFF_MENU = {"menu_add", "menu_remove", "menu_price", "menu_show_admin"}
STAFF = STAFF_MENU | {"stats"}
UK_PHRASES = (
    "меню геншин",
    "розкидай таро",
    "новини Steam",
    "зроби опитування",
    "порадь аніме на вечір",
)
EN_PHRASES = (
    "genshin menu",
    "deal tarot",
    "Steam news",
    "make a poll",
    "recommend an anime for tonight",
)


class FakeBot:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def set_my_commands(self, commands, scope=None, language_code=None) -> None:
        names = tuple(item.command for item in commands)
        scope_name = type(scope).__name__ if scope is not None else None
        chat_id = getattr(scope, "chat_id", None)
        user_id = getattr(scope, "user_id", None)
        self.calls.append(("commands", names, scope_name, language_code, chat_id, user_id))

    async def set_chat_menu_button(self, menu_button=None) -> None:
        self.calls.append(("menu", type(menu_button).__name__))


def _help_text(language_pack, chat_type: str) -> str:
    return language_pack.HELP_PRIVATE if chat_type == "private" else language_pack.HELP_GROUP


def test_public_menus_list_only_commands_anyone_can_use() -> None:
    for language in ("uk", "en"):
        private = {item.command for item in private_commands(language)}
        group = {item.command for item in group_commands(language)}
        assert STAFF.isdisjoint(private)
        assert STAFF.isdisjoint(group)
        assert {"help", "menu", "taro", "capabilities", "docs", "todo"} <= private
        assert {"help", "menu", "taro", "moderate", "report", "todo"} <= group
        todo_uk = next(item for item in group_commands("uk") if item.command == "todo")
        assert todo_uk.description == "Список справ"
        assert todo_uk.description != "Задачі"


@pytest.mark.asyncio
async def test_register_command_scopes_keeps_staff_commands_with_admins() -> None:
    bot = FakeBot()
    await register_command_scopes(bot, admin_ids=[1001, 1002], maintenance_chat_id=-2002)  # type: ignore[arg-type]
    public = [
        call
        for call in bot.calls
        if call[0] == "commands"
        and call[2]
        in {
            "BotCommandScopeAllPrivateChats",
            "BotCommandScopeAllGroupChats",
            "BotCommandScopeAllChatAdministrators",
        }
    ]
    assert public
    for _kind, names, _scope, _lang, _chat, _user in public:
        assert STAFF.isdisjoint(names)

    admin_dm = [
        call
        for call in bot.calls
        if call[0] == "commands" and call[2] == "BotCommandScopeChat" and call[4] in {1001, 1002}
    ]
    assert {call[4] for call in admin_dm} == {1001, 1002}
    for _kind, names, _scope, _lang, _chat, _user in admin_dm:
        assert STAFF_MENU <= set(names)
        assert "stats" not in names

    maintenance = [
        call
        for call in bot.calls
        if call[0] == "commands"
        and call[2] == "BotCommandScopeChatMember"
        and call[4] == -2002
        and call[5] in {1001, 1002}
    ]
    assert {(call[4], call[5]) for call in maintenance} == {(-2002, 1001), (-2002, 1002)}
    for _kind, names, _scope, _lang, _chat, _user in maintenance:
        assert STAFF <= set(names)


def test_ukrainian_help_starts_with_phrase_examples_then_commands() -> None:
    for chat_type in ("private", "supergroup"):
        text = _help_text(uk, chat_type)
        first_command = min(text.find(token) for token in ("/menu", "/help", "/news") if token in text)
        assert first_command > 0
        for phrase in UK_PHRASES:
            at = text.find(phrase)
            assert at != -1, phrase
            assert at < first_command, phrase
        assert "/menu" in text[first_command:]


def test_english_help_starts_with_phrase_examples_then_commands() -> None:
    for chat_type in ("private", "supergroup"):
        text = _help_text(en, chat_type)
        first_command = min(text.find(token) for token in ("/menu", "/help", "/news") if token in text)
        assert first_command > 0
        for phrase in EN_PHRASES:
            at = text.find(phrase)
            assert at != -1, phrase
            assert at < first_command, phrase


@pytest.mark.asyncio
async def test_help_service_keeps_phrases_before_commands() -> None:
    commands = CommandService(
        users=None,  # type: ignore[arg-type]
        privacy=None,  # type: ignore[arg-type]
        menu=None,  # type: ignore[arg-type]
        ops=None,  # type: ignore[arg-type]
        moderation=None,  # type: ignore[arg-type]
    )
    private = await commands.help(chat_type="private", language="uk")
    group = await commands.help(chat_type="supergroup", language="uk")
    assert "меню геншин" in private
    assert "меню геншин" in group
    assert private.find("меню геншин") < private.find("/menu")
    assert group.find("меню геншин") < group.find("/menu")
    assert "/docs" in private and "/docs" in group
