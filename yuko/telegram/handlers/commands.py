"""Commands for the rewrite. Later steps add memory, settings, and staff actions."""

from __future__ import annotations

from aiogram import Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from yuko.services.commands import CommandService
from yuko.services.stickers import StickerCatalog
from yuko.telegram.context import BotIdentity, command_target, thread_id_of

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
    )


@router.message(Command("start"))
async def cmd_start(message: Message, command: CommandObject, commands: CommandService, bot_identity: BotIdentity) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    text = await commands.start(chat_type=str(message.chat.type), language=language, payload=command.args)
    await message.reply(text)


@router.message(Command("help"))
async def cmd_help(message: Message, commands: CommandService, bot_identity: BotIdentity) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    await message.reply(await commands.help(chat_type=str(message.chat.type), language=language))


@router.message(Command("privacy"))
async def cmd_privacy(message: Message, commands: CommandService, bot_identity: BotIdentity) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    await message.reply(await commands.privacy(language))


@router.message(Command("language"))
async def cmd_language(
    message: Message, command: CommandObject, commands: CommandService, bot_identity: BotIdentity
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    await message.reply(await commands.set_language(message.from_user.id, command.args or "", language))


@router.message(Command("dontreadme"))
async def cmd_opt_out(message: Message, commands: CommandService, bot_identity: BotIdentity) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    await message.reply(await commands.opt_out(message.from_user.id, language))


@router.message(Command("readmeplease"))
async def cmd_opt_in(message: Message, commands: CommandService, bot_identity: BotIdentity) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    await message.reply(await commands.opt_in(message.from_user.id, language))


@router.message(Command("idea"))
async def cmd_idea(
    message: Message,
    command: CommandObject,
    commands: CommandService,
    bot_identity: BotIdentity,
    bot: Bot,
    stickers: StickerCatalog,
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    reply, body = await commands.idea(
        user_id=message.from_user.id,
        chat_id=message.chat.id,
        body=command.args or "",
        language=language,
    )
    if body and commands.feedback_chat_id is not None:
        try:
            await bot.send_message(commands.feedback_chat_id, reply)
            await bot.forward_message(commands.feedback_chat_id, message.chat.id, message.message_id)
        except Exception:
            pass
    sticker = stickers.file_id_for("shy")
    if sticker and body:
        await message.answer_sticker(sticker)
    await message.reply(reply)


@router.message(Command("menu"))
async def cmd_menu(message: Message, commands: CommandService, bot_identity: BotIdentity) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    await message.answer(await commands.menu(language))


@router.message(Command("news"))
async def cmd_news(message: Message, commands: CommandService, bot_identity: BotIdentity) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    await message.answer(await commands.news(language))


@router.message(Command("search"))
async def cmd_search(
    message: Message, command: CommandObject, commands: CommandService, bot_identity: BotIdentity
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    await message.reply(await commands.search(command.args or "", language), disable_web_page_preview=True)


@router.message(Command("report"))
async def cmd_report(
    message: Message,
    command: CommandObject,
    commands: CommandService,
    bot_identity: BotIdentity,
    bot: Bot,
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    replied = message.reply_to_message
    excerpt = ""
    reported_id = None
    reported_name = ""
    reported_message_id = None
    if replied is not None:
        excerpt = replied.text or replied.caption or ""
        reported_id = replied.from_user.id if replied.from_user else None
        reported_name = (replied.from_user.first_name if replied.from_user else "") or ""
        reported_message_id = replied.message_id
    ack, staff = await commands.report(
        chat_id=message.chat.id,
        thread_id=thread_id_of(message),
        reporter_id=message.from_user.id,
        reporter_name=message.from_user.first_name or "",
        reported_user_id=reported_id,
        reported_name=reported_name,
        reported_message_id=reported_message_id,
        excerpt=excerpt,
        reason=(command.args or "").strip(),
        language=language,
        has_reply=replied is not None,
    )
    await message.reply(ack)
    if staff and commands.moderation_chat_id is not None:
        try:
            await bot.send_message(commands.moderation_chat_id, staff)
            if replied is not None:
                await bot.forward_message(commands.moderation_chat_id, message.chat.id, replied.message_id)
        except Exception:
            pass
