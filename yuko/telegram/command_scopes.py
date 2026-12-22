"""Command menus for private chats, groups, and group administrators."""

from __future__ import annotations

from aiogram import Bot
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllChatAdministrators,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    MenuButtonCommands,
)

_PRIVATE = {
    "uk": (
        ("start", "Почати"),
        ("help", "Допомога"),
        ("settings", "Налаштування"),
        ("memory", "Пам'ять"),
        ("tasks", "Задачі"),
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
        ("menu_add", "Додати позицію меню"),
        ("menu_remove", "Прибрати позицію меню"),
        ("menu_price", "Змінити ціну"),
        ("menu_show_admin", "Показати меню для адміна"),
    ),
    "en": (
        ("start", "Start"),
        ("help", "Help"),
        ("settings", "Settings"),
        ("memory", "Memory"),
        ("tasks", "Tasks"),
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
        ("menu_add", "Add a menu item"),
        ("menu_remove", "Remove a menu item"),
        ("menu_price", "Change a price"),
        ("menu_show_admin", "Show the admin menu"),
    ),
}

_GROUP = {
    "uk": (
        ("help", "Допомога", False),
        ("menu", "Меню", False),
        ("news", "Аніме", False),
        ("search", "Пошук", False),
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

_ADMIN_EXTRA = {
    "uk": (
        ("menu_add", "Додати позицію меню"),
        ("menu_remove", "Прибрати позицію меню"),
        ("menu_price", "Змінити ціну"),
        ("menu_show_admin", "Показати меню для адміна"),
        ("stats", "Статистика (maintenance)"),
    ),
    "en": (
        ("menu_add", "Add a menu item"),
        ("menu_remove", "Remove a menu item"),
        ("menu_price", "Change a price"),
        ("menu_show_admin", "Show the admin menu"),
        ("stats", "Stats (maintenance)"),
    ),
}


def private_commands(language: str) -> list[BotCommand]:
    return [BotCommand(command=name, description=label) for name, label in _PRIVATE[language]]


def group_commands(language: str) -> list[BotCommand]:
    return [
        BotCommand(command=name, description=label, is_ephemeral=True if ephemeral else None)
        for name, label, ephemeral in _GROUP[language]
    ]


def admin_commands(language: str) -> list[BotCommand]:
    commands = group_commands(language)
    commands.extend(BotCommand(command=name, description=label) for name, label in _ADMIN_EXTRA[language])
    return commands


async def register_command_scopes(bot: Bot) -> None:
    for language in ("uk", "en"):
        await bot.set_my_commands(
            private_commands(language),
            scope=BotCommandScopeAllPrivateChats(),
            language_code=language,
        )
        await bot.set_my_commands(
            group_commands(language),
            scope=BotCommandScopeAllGroupChats(),
            language_code=language,
        )
        await bot.set_my_commands(
            admin_commands(language),
            scope=BotCommandScopeAllChatAdministrators(),
            language_code=language,
        )
    await bot.set_my_commands(private_commands("uk"), scope=BotCommandScopeAllPrivateChats())
    await bot.set_my_commands(group_commands("uk"), scope=BotCommandScopeAllGroupChats())
    await bot.set_my_commands(admin_commands("uk"), scope=BotCommandScopeAllChatAdministrators())
    try:
        await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    except Exception:
        pass
