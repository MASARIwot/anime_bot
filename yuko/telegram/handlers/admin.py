"""Menu administration and operator /stats + /docs. Allowed only for configured admin ids."""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from yuko.services.commands import CommandService
from yuko.services.docs_publish import DocsPublishService
from yuko.services.menu import MenuService
from yuko.services.metrics import StatsService
from yuko.telegram.context import BotIdentity, command_target

logger = logging.getLogger(__name__)

router = Router()


def _aimed_elsewhere(message: Message, bot: BotIdentity) -> bool:
    _, target = command_target(message.text or "")
    if not target:
        return False
    return target != (bot.username or "").lower()


async def _language(commands: CommandService, message: Message) -> str:
    user = message.from_user
    return await commands.language_for(
        user.id if user else 0,
        message.text or "",
        user.language_code if user else None,
        chat_type=str(message.chat.type),
    )


@router.message(Command("menu_add"))
async def menu_add(
    message: Message,
    command: CommandObject,
    commands: CommandService,
    menu_board: MenuService,
    bot_identity: BotIdentity,
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    reply = await menu_board.admin_add(message.from_user.id, command.args or "", language)
    if reply is None:
        return
    await message.reply(reply)


@router.message(Command("menu_remove"))
async def menu_remove(
    message: Message,
    command: CommandObject,
    commands: CommandService,
    menu_board: MenuService,
    bot_identity: BotIdentity,
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    reply = await menu_board.admin_remove(message.from_user.id, command.args or "", language)
    if reply is None:
        return
    await message.reply(reply)


@router.message(Command("menu_price"))
async def menu_price(
    message: Message,
    command: CommandObject,
    commands: CommandService,
    menu_board: MenuService,
    bot_identity: BotIdentity,
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    reply = await menu_board.admin_price(message.from_user.id, command.args or "", language)
    if reply is None:
        return
    await message.reply(reply)


@router.message(Command("menu_show_admin"))
async def menu_show_admin(
    message: Message,
    commands: CommandService,
    menu_board: MenuService,
    bot_identity: BotIdentity,
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    reply = await menu_board.admin_show(message.from_user.id, language)
    if reply is None:
        return
    await message.reply(reply)


@router.message(Command("stats"))
async def stats_command(
    message: Message,
    bot_identity: BotIdentity,
    stats: StatsService,
) -> None:
    """Latency/counters for maintenance chat only (ADMIN_IDS + MAINTENANCE_CHAT_ID)."""
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    if not stats.allowed(user_id=message.from_user.id, chat_id=message.chat.id):
        return
    text = await stats.render()
    await message.reply(text, disable_web_page_preview=True)


@router.message(Command("docs"))
async def docs_command(
    message: Message,
    bot_identity: BotIdentity,
    docs: DocsPublishService,
) -> None:
    """Publish docs/architecture.md to Telegraph; same maintenance gate as /stats."""
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    if not docs.allowed(user_id=message.from_user.id, chat_id=message.chat.id):
        return
    try:
        result = await docs.publish("architecture")
    except Exception:
        logger.exception("Operator /docs publish failed")
        await message.reply("Не вдалося опублікувати docs на Telegraph.")
        return
    # Plain telegra.ph URL — Telegram opens Instant View / page (not a Mini App).
    await message.reply(result.url)
