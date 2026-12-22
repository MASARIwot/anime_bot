"""Menu administration, operator /stats, and public /docs plus /capabilities."""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from yuko.i18n import catalog
from yuko.services.commands import CommandService
from yuko.services.docs_publish import DocsPublishService
from yuko.services.menu import MenuService
from yuko.services.metrics import StatsService
from yuko.telegram.context import BotIdentity, command_aimed_elsewhere

logger = logging.getLogger(__name__)

router = Router()


def _aimed_elsewhere(message: Message, bot: BotIdentity) -> bool:
    return command_aimed_elsewhere(message.text or "", bot)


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


def _stats_language(message: Message) -> str:
    code = ""
    if message.from_user is not None and message.from_user.language_code:
        code = message.from_user.language_code.lower()
    return "en" if code.startswith("en") else "uk"


@router.message(Command("stats", ignore_mention=True, ignore_case=True))
async def stats_command(
    message: Message,
    bot_identity: BotIdentity,
    stats: StatsService,
) -> None:
    """Latency/counters for maintenance chat only (ADMIN_IDS + MAINTENANCE_CHAT_ID).

    ``ignore_mention`` lets ``/stats@oldname`` reach this handler. Aiogram would
    otherwise drop a foreign mention before the handler, and the catch-all would
    swallow the leftover slash text with no reply.
    """
    if message.from_user is None:
        return
    allowed = stats.allowed(user_id=message.from_user.id, chat_id=message.chat.id)
    if _aimed_elsewhere(message, bot_identity):
        if not allowed:
            return
        username = (bot_identity.username or "").strip()
        strings = catalog(_stats_language(message))
        hint = (
            strings.STATS_WRONG_BOT.format(username=username)
            if username
            else strings.STATS_RESEND
        )
        await message.reply(hint)
        return
    if not allowed:
        return
    text = await stats.render(language=_stats_language(message))
    await message.reply(text, disable_web_page_preview=True)


async def _publish_public_doc(
    message: Message,
    docs: DocsPublishService,
    *,
    doc_id: str,
    command_name: str,
    language: str,
) -> None:
    """Publish one catalog doc variant to Telegraph and reply with the page URL."""
    try:
        result = await docs.publish(doc_id, language)
    except Exception:
        logger.exception("/%s publish failed", command_name)
        await message.reply(catalog(language).DOCS_PUBLISH_FAILED)
        return
    # Plain telegra.ph URL — Telegram opens Instant View / page (not a Mini App).
    await message.reply(result.url)


@router.message(Command("docs"))
async def docs_command(
    message: Message,
    bot_identity: BotIdentity,
    docs: DocsPublishService,
    commands: CommandService,
) -> None:
    """Publish docs/architecture.md to Telegraph in any chat."""
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    await _publish_public_doc(
        message, docs, doc_id="architecture", command_name="docs", language=language
    )


@router.message(Command("capabilities"))
async def capabilities_command(
    message: Message,
    bot_identity: BotIdentity,
    docs: DocsPublishService,
    commands: CommandService,
    command: CommandObject | None = None,
) -> None:
    """Publish the capabilities page in any chat: Ukrainian unless the person chose English."""
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    requested = command.args if command is not None else None
    language = await commands.reference_language(message.from_user.id, requested)
    await _publish_public_doc(
        message, docs, doc_id="capabilities", command_name="capabilities", language=language
    )
