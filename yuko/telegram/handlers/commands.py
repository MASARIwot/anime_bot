"""Commands for the rewrite. Later steps add staff actions."""

from __future__ import annotations

from aiogram import Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from yuko.domain.tarot import THREE_CARD_COUNT, TarotSpreadAsk, parse_tarot_spread_ask
from yuko.domain.turn import TurnResult
from yuko.domain.view import Screen
from yuko.i18n import catalog
from yuko.services.commands import CommandService
from yuko.services.reports import ReportService
from yuko.services.memory import MemoryService
from yuko.services.menu import MenuService
from yuko.services.picker import AnimePickerService
from yuko.services.privacy import PrivacyService
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.services.tarot import TarotSpreadService
from yuko.services.turn import TurnService
from yuko.services.work import WorkContext, WorkService
from yuko.telegram.context import (
    BotIdentity,
    command_aimed_elsewhere,
    thread_id_of,
    turn_request_from_message,
)
from yuko.telegram.handlers.staff import post_staff_case
from yuko.telegram.presenters.send import send_dm_screen, send_screen, send_turn_result, try_ephemeral
from yuko.telegram.presenters.keyboards import markup_for
from yuko.telegram.presenters.escaping import prepared_text

router = Router()


async def _maybe_event_sticker(
    message: Message,
    stickers: StickerCatalog,
    cooldown: StickerCooldown | None,
    event: str,
    *,
    require_cooldown: bool = True,
) -> None:
    mood = stickers.event_mood(event)
    file_id = stickers.file_id_for(mood)
    if not file_id:
        return
    if require_cooldown and cooldown is not None and not cooldown.allow(message.chat.id):
        return
    if require_cooldown and cooldown is None:
        return
    try:
        await message.answer_sticker(file_id)
    except Exception:
        pass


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


async def _send_personal(
    message: Message,
    bot: Bot,
    screen: Screen,
    *,
    bot_identity: BotIdentity,
    privacy: PrivacyService | None,
    user_id: int,
    kind: str,
    fallback: Screen | None = None,
    try_dm: bool = False,
    memory: MemoryService | None = None,
) -> Message | None:
    group = str(message.chat.type) in {"group", "supergroup"}
    delivered_chat = message.chat.id
    sent: Message | None = None
    if group:
        thread = thread_id_of(message) or None
        sent = await try_ephemeral(
            bot,
            chat_id=message.chat.id,
            user_id=user_id,
            text=prepared_text(screen.text, already_html=screen.html),
            markup=markup_for(screen, bot_username=bot_identity.username),
            thread_id=thread,
            document=screen.rich,
        )
        if sent is None and try_dm:
            binding = await memory.screen_binding(screen) if memory is not None else None
            if memory is not None:
                await memory.relocate_screen(screen, user_id)
            sent = await send_dm_screen(
                bot,
                user_id=user_id,
                screen=screen,
                bot_username=bot_identity.username,
            )
            if sent is not None:
                delivered_chat = user_id
            elif memory is not None and binding is not None:
                await memory.relocate_screen(screen, binding[0], binding[1])
        if sent is None:
            # Personal facts stay out of the shared timeline.
            notice = fallback if fallback is not None else screen
            sent = await send_screen(message, notice, bot_username=bot_identity.username)
            delivered_chat = message.chat.id
    else:
        sent = await send_screen(message, screen, bot_username=bot_identity.username)
    if sent is not None and privacy is not None:
        await privacy.record_copy(
            chat_id=delivered_chat,
            message_id=sent.ephemeral_message_id or sent.message_id,
            user_id=user_id,
            kind=kind,
        )
    return sent


async def _open_memory(
    message: Message,
    bot: Bot,
    memory: MemoryService,
    privacy: PrivacyService,
    commands: CommandService,
    bot_identity: BotIdentity,
    *,
    include_pending: bool = False,
    grouped: bool = False,
) -> None:
    if message.from_user is None:
        return
    language = await _language(commands, message)
    group = str(message.chat.type) in {"group", "supergroup"}
    if group:
        notice = memory.group_memory_notice(language)
        screen = await memory.memory_screen(
            user_id=message.from_user.id,
            chat_id=message.chat.id,
            language=language,
        )
        await _send_personal(
            message,
            bot,
            screen,
            bot_identity=bot_identity,
            privacy=privacy,
            user_id=message.from_user.id,
            kind="memory",
            fallback=notice,
            try_dm=True,
            memory=memory,
        )
        return
    if include_pending:
        for pending in await memory.pending_confirmation_screens(message.from_user.id, language):
            binding = await memory.screen_binding(pending)
            await memory.relocate_screen(pending, message.chat.id)
            sent = await _send_personal(
                message,
                bot,
                pending,
                bot_identity=bot_identity,
                privacy=privacy,
                user_id=message.from_user.id,
                kind="confirmation",
            )
            if sent is None and binding is not None:
                await memory.relocate_screen(pending, binding[0], binding[1])
    # Deep link from a group uses grouped=True so café facts are not "missing" in the DM.
    screen = await memory.memory_screen(
        user_id=message.from_user.id,
        chat_id=message.chat.id,
        language=language,
        grouped=grouped,
    )
    await _send_personal(
        message, bot, screen, bot_identity=bot_identity, privacy=privacy, user_id=message.from_user.id, kind="memory"
    )


async def _open_settings(
    message: Message,
    bot: Bot,
    memory: MemoryService,
    privacy: PrivacyService,
    commands: CommandService,
    bot_identity: BotIdentity,
) -> None:
    if message.from_user is None:
        return
    language = await _language(commands, message)
    if str(message.chat.type) in {"group", "supergroup"}:
        screen = await privacy.settings_screen(message.from_user.id, language, message.chat.id)
        await _send_personal(
            message,
            bot,
            screen,
            bot_identity=bot_identity,
            privacy=privacy,
            user_id=message.from_user.id,
            kind="settings",
            fallback=privacy.group_settings_notice(language),
        )
        return
    screen = await privacy.settings_screen(message.from_user.id, language, message.chat.id)
    await _send_personal(
        message, bot, screen, bot_identity=bot_identity, privacy=privacy, user_id=message.from_user.id, kind="settings"
    )
    facts = await memory.memory_screen(
        user_id=message.from_user.id,
        chat_id=message.chat.id,
        language=language,
        grouped=True,
    )
    await _send_personal(
        message, bot, facts, bot_identity=bot_identity, privacy=privacy, user_id=message.from_user.id, kind="memory"
    )


@router.message(Command("start"))
async def cmd_start(
    message: Message,
    command: CommandObject,
    commands: CommandService,
    bot_identity: BotIdentity,
    bot: Bot,
    memory: MemoryService,
    privacy: PrivacyService,
    stickers: StickerCatalog | None = None,
    sticker_cooldown: StickerCooldown | None = None,
    watch=None,
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    payload = (command.args or "").strip()
    if str(message.chat.type) == "private" and payload == "settings":
        await _open_settings(message, bot, memory, privacy, commands, bot_identity)
        return
    if str(message.chat.type) == "private" and payload == "memory":
        await _open_memory(
            message,
            bot,
            memory,
            privacy,
            commands,
            bot_identity,
            include_pending=True,
            grouped=True,
        )
        return
    if str(message.chat.type) == "private" and watch is not None and payload == "tasks":
        await _open_tasks(message, bot, watch, privacy, commands, bot_identity)
        return
    if str(message.chat.type) == "private" and watch is not None and payload.startswith("watch_"):
        try:
            task_id = int(payload.split("_", 1)[1])
        except ValueError:
            task_id = 0
        prompt = await watch.continue_setup(task_id, message.from_user.id, message.chat.id, language)
        if prompt is not None:
            from yuko.telegram.presenters.send import send_watch_prompt

            await send_watch_prompt(
                bot=bot,
                message=message,
                prompt=prompt,
                watch=watch,
                user_id=message.from_user.id,
                bot_username=bot_identity.username,
                privacy=privacy,
            )
            return
    if str(message.chat.type) == "private" and watch is not None and payload.startswith("task_"):
        try:
            task_id = int(payload.split("_", 1)[1])
        except ValueError:
            task_id = 0
        screen = await watch.task_screen(task_id, message.from_user.id, message.chat.id, language)
        if screen is not None:
            await _send_personal(
                message,
                bot,
                screen,
                bot_identity=bot_identity,
                privacy=privacy,
                user_id=message.from_user.id,
                kind="tasks",
            )
            return
    text = await commands.start(chat_type=str(message.chat.type), language=language, payload=command.args)
    if stickers is not None and not (command.args or "").strip():
        await _maybe_event_sticker(message, stickers, sticker_cooldown, "start")
    await message.reply(text)


async def _open_tasks(
    message: Message,
    bot: Bot,
    watch,
    privacy: PrivacyService,
    commands: CommandService,
    bot_identity: BotIdentity,
) -> None:
    if message.from_user is None:
        return
    language = await _language(commands, message)
    for copy in await watch.stale_force_reply_copies(
        user_id=message.from_user.id, chat_id=message.chat.id
    ):
        try:
            await bot.delete_message(copy.chat_id, copy.message_id)
        except Exception:
            pass
    screen = await watch.tasks_screen(
        user_id=message.from_user.id,
        chat_id=message.chat.id,
        thread_id=thread_id_of(message),
        language=language,
    )
    group = str(message.chat.type) in {"group", "supergroup"}
    if group:
        await _send_personal(
            message,
            bot,
            screen,
            bot_identity=bot_identity,
            privacy=privacy,
            user_id=message.from_user.id,
            kind="tasks",
            fallback=watch.group_tasks_notice(language),
        )
        return
    await _send_personal(
        message,
        bot,
        screen,
        bot_identity=bot_identity,
        privacy=privacy,
        user_id=message.from_user.id,
        kind="tasks",
    )


@router.message(Command("todo"))
async def cmd_todo(
    message: Message,
    command: CommandObject,
    commands: CommandService,
    bot_identity: BotIdentity,
    work: WorkService | None = None,
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None or work is None:
        return
    language = await _language(commands, message)
    reply = message.reply_to_message.from_user if message.reply_to_message is not None else None
    request = turn_request_from_message(message, bot=bot_identity)
    screen = await work.handle_command(
        command.args,
        WorkContext(
            user_id=message.from_user.id,
            chat_id=message.chat.id,
            thread_id=thread_id_of(message),
            chat_type=str(message.chat.type),
            language=language,
            reply_to_user_id=reply.id if reply is not None else None,
            mentions=request.mentions,
            bot_id=bot_identity.id,
        ),
    )
    await send_screen(message, screen, bot_username=bot_identity.username)


@router.message(Command("tasks"))
async def cmd_tasks(
    message: Message,
    commands: CommandService,
    bot_identity: BotIdentity,
    bot: Bot,
    privacy: PrivacyService,
    watch=None,
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None or watch is None:
        return
    await _open_tasks(message, bot, watch, privacy, commands, bot_identity)


@router.message(Command("memory"))
async def cmd_memory(
    message: Message,
    commands: CommandService,
    bot_identity: BotIdentity,
    bot: Bot,
    memory: MemoryService,
    privacy: PrivacyService,
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    await _open_memory(
        message,
        bot,
        memory,
        privacy,
        commands,
        bot_identity,
        include_pending=str(message.chat.type) == "private",
    )


@router.message(Command("settings"))
async def cmd_settings(
    message: Message,
    commands: CommandService,
    bot_identity: BotIdentity,
    bot: Bot,
    memory: MemoryService,
    privacy: PrivacyService,
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    await _open_settings(message, bot, memory, privacy, commands, bot_identity)


@router.message(Command("help"))
async def cmd_help(message: Message, commands: CommandService, bot_identity: BotIdentity) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    await message.reply(await commands.help(chat_type=str(message.chat.type), language=language))


@router.message(Command("taro"))
async def cmd_taro(
    message: Message,
    bot: Bot,
    bot_identity: BotIdentity,
    commands: CommandService,
    tarot_spread: TarotSpreadService,
    turns: TurnService,
    stickers: StickerCatalog,
    sticker_cooldown: StickerCooldown,
    memory: MemoryService | None = None,
    privacy: PrivacyService | None = None,
) -> None:
    """Deal the same 3-card hash-seeded spread as «Розклади карти таро»; ``/taro day`` is the card of the day."""
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    request = turn_request_from_message(message, bot=bot_identity)
    view = await tarot_spread.open_view(
        request,
        language=language,
        ask=parse_tarot_spread_ask(request.text)
        or TarotSpreadAsk(count=THREE_CARD_COUNT, raw_text=request.text),
        chat_id=message.chat.id,
        thread_id=thread_id_of(message),
    )
    if view is None:
        return
    await turns.remember_tarot_spread(request, view)
    result = TurnResult(
        kind="reply",
        messages=(view.message,),
        chat_id=message.chat.id,
        thread_id=thread_id_of(message),
        user_id=message.from_user.id,
        language=language,
        steps=("tarot_repeat" if view.repeat else "tarot_spread",),
        screen=view.screen,
        tarot_prompt=view.prompt,
    )
    await send_turn_result(
        bot=bot,
        message=message,
        result=result,
        catalog=stickers,
        cooldown=sticker_cooldown,
        turns=turns,
        memory=memory,
        privacy=privacy,
        bot_username=bot_identity.username,
        tarot=tarot_spread,
    )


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
async def cmd_opt_in(
    message: Message,
    commands: CommandService,
    bot_identity: BotIdentity,
    stickers: StickerCatalog | None = None,
    sticker_cooldown: StickerCooldown | None = None,
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    if stickers is not None:
        await _maybe_event_sticker(message, stickers, sticker_cooldown, "opt_in")
    await message.reply(await commands.opt_in(message.from_user.id, language))


@router.message(Command("idea"))
async def cmd_idea(
    message: Message,
    command: CommandObject,
    commands: CommandService,
    bot_identity: BotIdentity,
    bot: Bot,
    stickers: StickerCatalog,
    sticker_cooldown: StickerCooldown | None = None,
    privacy: PrivacyService | None = None,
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
            posted = await bot.send_message(commands.feedback_chat_id, reply)
            forwarded = await bot.forward_message(
                commands.feedback_chat_id, message.chat.id, message.message_id
            )
            if privacy_record := getattr(commands, "record_copy", None):
                _ = privacy_record
            await commands.remember_staff_copy(
                chat_id=commands.feedback_chat_id,
                message_id=posted.message_id,
                user_id=message.from_user.id,
                kind="feedback",
            )
            await commands.remember_staff_copy(
                chat_id=commands.feedback_chat_id,
                message_id=forwarded.message_id,
                user_id=message.from_user.id,
                kind="feedback",
            )
        except Exception:
            pass
    if body:
        # Body present → shy path; empty idea prompt stays text-only.
        await _maybe_event_sticker(
            message, stickers, sticker_cooldown, "idea", require_cooldown=False
        )
    await message.reply(reply)


@router.message(Command("menu"))
async def cmd_menu(
    message: Message,
    commands: CommandService,
    bot_identity: BotIdentity,
    menu_board: MenuService,
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    screen = await menu_board.board(language, message.chat.id, thread_id_of(message))
    await send_screen(message, screen, bot_username=bot_identity.username)


@router.message(Command("news"))
async def cmd_news(
    message: Message,
    commands: CommandService,
    bot_identity: BotIdentity,
    picker: AnimePickerService,
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    screen = await picker.news_screen(language, message.chat.id, thread_id_of(message))
    await send_screen(message, screen, bot_username=bot_identity.username)


@router.message(Command("search"))
async def cmd_search(
    message: Message, command: CommandObject, commands: CommandService, bot_identity: BotIdentity
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    screen = await commands.search_screen(command.args or "", language)
    await send_screen(message, screen, bot_username=bot_identity.username)


async def _refresh_delete_rights(bot: Bot, message: Message, reports: ReportService, bot_identity: BotIdentity) -> None:
    if bot_identity.id <= 0:
        return
    try:
        member = await bot.get_chat_member(message.chat.id, bot_identity.id)
    except Exception:
        return
    status = str(getattr(member, "status", "") or "")
    admin = status in {"administrator", "creator"}
    can_delete = status == "creator" or bool(getattr(member, "can_delete_messages", False))
    await reports.refresh_rights(
        message.chat.id,
        bot_is_admin=admin,
        can_delete_messages=can_delete and admin,
        chat_type=str(message.chat.type),
        title=message.chat.title,
    )


@router.message(Command("report"))
async def cmd_report(
    message: Message,
    command: CommandObject,
    commands: CommandService,
    bot_identity: BotIdentity,
    bot: Bot,
    reports: ReportService,
) -> None:
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    replied = message.reply_to_message
    excerpt = ""
    reported_id = None
    reported_name = ""
    reported_message_id = None
    message_date = None
    if replied is not None:
        excerpt = replied.text or replied.caption or ""
        reported_id = replied.from_user.id if replied.from_user else None
        reported_name = (replied.from_user.first_name if replied.from_user else "") or ""
        reported_message_id = replied.message_id
        message_date = replied.date
        await _refresh_delete_rights(bot, message, reports, bot_identity)
    case = await reports.open_case(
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
        message_date=message_date,
        chat_type=str(message.chat.type),
    )
    if not case.has_staff_post:
        await message.reply(case.ack)
        return
    delivered = await post_staff_case(
        bot=bot,
        reports=reports,
        case=case,
        source=message,
        bot_identity=bot_identity,
    )
    await message.reply(case.reply_for(delivered=delivered))


@router.message(Command("moderate"))
async def cmd_moderate(
    message: Message,
    command: CommandObject,
    commands: CommandService,
    bot_identity: BotIdentity,
    bot: Bot,
    reports: ReportService,
) -> None:
    """Reply /moderate → Support Block/No (+ delete). Ordinary tags stay café chat."""
    if _aimed_elsewhere(message, bot_identity) or message.from_user is None:
        return
    language = await _language(commands, message)
    strings = catalog(language)
    replied = message.reply_to_message
    # Manual Support needs a reply to a member (not the bot).
    if (
        replied is None
        or replied.from_user is None
        or (bot_identity.id and replied.from_user.id == bot_identity.id)
    ):
        await message.reply(strings.MODERATE_NEED_REPLY)
        return
    await _refresh_delete_rights(bot, message, reports, bot_identity)
    case = await reports.open_mention_review_case(
        chat_id=message.chat.id,
        thread_id=thread_id_of(message),
        reporter_id=message.from_user.id,
        reporter_name=message.from_user.first_name or "",
        reported_user_id=replied.from_user.id,
        reported_name=replied.from_user.first_name or "",
        reported_message_id=replied.message_id,
        excerpt=replied.text or replied.caption or "",
        reason=(command.args or "").strip(),
        language=language,
        message_date=replied.date,
        reported_username=replied.from_user.username,
        chat_type=str(message.chat.type),
    )
    delivered = await post_staff_case(
        bot=bot,
        reports=reports,
        case=case,
        source=message,
        bot_identity=bot_identity,
    )
    await message.reply(case.reply_for(delivered=delivered))
