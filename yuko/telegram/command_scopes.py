"""Command menus for private chats, groups, and staff admins."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from aiogram import Bot
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllChatAdministrators,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeChat,
    BotCommandScopeChatMember,
    MenuButtonCommands,
)

logger = logging.getLogger(__name__)

_PRIVATE = {
    "uk": (
        ("start", "Почати"),
        ("help", "Допомога"),
        ("settings", "Налаштування"),
        ("memory", "Пам'ять"),
        ("tasks", "Задачі"),
        ("todo", "Список справ"),
        ("menu", "Меню"),
        ("news", "Аніме"),
        ("search", "Пошук"),
        ("privacy", "Конфіденційність"),
        ("language", "Мова"),
        ("idea", "Ідея"),
        ("docs", "Документація"),
        ("capabilities", "Що вміє бот"),
        ("taro", "Розклад таро"),
        ("dontreadme", "Не читати мої повідомлення"),
        ("readmeplease", "Знову читати мої повідомлення"),
    ),
    "en": (
        ("start", "Start"),
        ("help", "Help"),
        ("settings", "Settings"),
        ("memory", "Memory"),
        ("tasks", "Tasks"),
        ("todo", "Todo list"),
        ("menu", "Menu"),
        ("news", "Anime"),
        ("search", "Search"),
        ("privacy", "Privacy"),
        ("language", "Language"),
        ("idea", "Idea"),
        ("docs", "Docs"),
        ("capabilities", "What the bot can do"),
        ("taro", "Tarot spread"),
        ("dontreadme", "Stop reading my messages"),
        ("readmeplease", "Read my messages again"),
    ),
}

_GROUP = {
    "uk": (
        ("help", "Допомога", False),
        ("menu", "Меню", False),
        ("news", "Аніме", False),
        ("search", "Пошук", False),
        ("todo", "Список справ", False),
        ("report", "Скарга", False),
        ("moderate", "Модерація", False),
        ("privacy", "Конфіденційність", False),
        ("idea", "Ідея", False),
        ("docs", "Документація", False),
        ("capabilities", "Що вміє бот", False),
        ("taro", "Розклад таро", False),
        ("language", "Мова", False),
        ("memory", "Пам'ять", True),
        ("settings", "Налаштування", True),
        ("tasks", "Задачі", True),
        ("dontreadme", "Не читати мої повідомлення", False),
        ("readmeplease", "Знову читати мої повідомлення", False),
    ),
    "en": (
        ("help", "Help", False),
        ("menu", "Menu", False),
        ("news", "Anime", False),
        ("search", "Search", False),
        ("todo", "Todo list", False),
        ("report", "Report", False),
        ("moderate", "Moderate", False),
        ("privacy", "Privacy", False),
        ("idea", "Idea", False),
        ("docs", "Docs", False),
        ("capabilities", "What the bot can do", False),
        ("taro", "Tarot spread", False),
        ("language", "Language", False),
        ("memory", "Memory", True),
        ("settings", "Settings", True),
        ("tasks", "Tasks", True),
        ("dontreadme", "Stop reading my messages", False),
        ("readmeplease", "Read my messages again", False),
    ),
}

_STAFF_MENU = {
    "uk": (
        ("menu_add", "Додати позицію меню"),
        ("menu_remove", "Прибрати позицію меню"),
        ("menu_price", "Змінити ціну"),
        ("menu_show_admin", "Показати меню для адміна"),
    ),
    "en": (
        ("menu_add", "Add a menu item"),
        ("menu_remove", "Remove a menu item"),
        ("menu_price", "Change a price"),
        ("menu_show_admin", "Show the admin menu"),
    ),
}

_STAFF_STATS = {
    "uk": (("stats", "Статистика (maintenance)"),),
    "en": (("stats", "Stats (maintenance)"),),
}


def private_commands(language: str) -> list[BotCommand]:
    return [BotCommand(command=name, description=label) for name, label in _PRIVATE[language]]


def group_commands(language: str) -> list[BotCommand]:
    return [
        BotCommand(command=name, description=label, is_ephemeral=True if ephemeral else None)
        for name, label, ephemeral in _GROUP[language]
    ]


def staff_private_commands(language: str) -> list[BotCommand]:
    commands = private_commands(language)
    commands.extend(BotCommand(command=name, description=label) for name, label in _STAFF_MENU[language])
    return commands


def maintenance_admin_commands(language: str) -> list[BotCommand]:
    commands = group_commands(language)
    commands.extend(BotCommand(command=name, description=label) for name, label in _STAFF_MENU[language])
    commands.extend(BotCommand(command=name, description=label) for name, label in _STAFF_STATS[language])
    return commands


def admin_commands(language: str) -> list[BotCommand]:
    """Staff commands shown to an ADMIN_IDS member in Maintenance."""
    return maintenance_admin_commands(language)


async def _set_commands(bot: Bot, commands: list[BotCommand], scope, language_code: str | None) -> None:
    await bot.set_my_commands(commands, scope=scope, language_code=language_code)


async def _set_staff_commands(bot: Bot, commands: list[BotCommand], scope, language_code: str | None) -> None:
    try:
        await bot.set_my_commands(commands, scope=scope, language_code=language_code)
    except Exception:
        logger.info(
            "Staff command menu was not set for %s",
            type(scope).__name__,
            extra={"chat_id": getattr(scope, "chat_id", None), "user_id": getattr(scope, "user_id", None)},
        )


async def register_command_scopes(
    bot: Bot,
    *,
    admin_ids: Sequence[int],
    maintenance_chat_id: int,
) -> None:
    for language in ("uk", "en"):
        await _set_commands(bot, private_commands(language), BotCommandScopeAllPrivateChats(), language)
        await _set_commands(bot, group_commands(language), BotCommandScopeAllGroupChats(), language)
        # Overwrite the old all-administrators staff list with the public group menu.
        await _set_commands(
            bot,
            group_commands(language),
            BotCommandScopeAllChatAdministrators(),
            language,
        )
    await _set_commands(bot, private_commands("uk"), BotCommandScopeAllPrivateChats(), None)
    await _set_commands(bot, group_commands("uk"), BotCommandScopeAllGroupChats(), None)
    await _set_commands(bot, group_commands("uk"), BotCommandScopeAllChatAdministrators(), None)

    for admin_id in admin_ids:
        dm_scope = BotCommandScopeChat(chat_id=admin_id)
        member_scope = BotCommandScopeChatMember(chat_id=maintenance_chat_id, user_id=admin_id)
        for language in ("uk", "en"):
            await _set_staff_commands(bot, staff_private_commands(language), dm_scope, language)
            await _set_staff_commands(bot, maintenance_admin_commands(language), member_scope, language)
        await _set_staff_commands(bot, staff_private_commands("uk"), dm_scope, None)
        await _set_staff_commands(bot, maintenance_admin_commands("uk"), member_scope, None)

    try:
        await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    except Exception:
        pass
