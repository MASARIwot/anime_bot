"""Ordinary messages, photos, stickers, and short videos. Registered last."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from aiogram import Bot, Router
from aiogram.enums import ChatAction
from aiogram.types import Message

from yuko.integrations.anime import AnimeLookup
from yuko.services.cafe_quiet import classify_quiet_reaction, is_cafe_group, is_staff_chat
from yuko.services.memory import MemoryService
from yuko.services.ops import OpsService
from yuko.services.privacy import PrivacyService
from yuko.services.reports import ReportService
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.services.turn import TurnService, wants_nearby_media
from yuko.settings import ConfigLoader
from yuko.telegram.context import BotIdentity, apply_prepared_media, command_target, turn_request_from_message
from yuko.telegram.handlers.commands import _refresh_delete_rights
from yuko.telegram.handlers.staff import post_staff_case
from yuko.telegram.media import prepare_media, recent_media_cache
from yuko.telegram.notices import send_notice
from yuko.telegram.presenters.reaction import set_quiet_reaction
from yuko.telegram.presenters.send import send_turn_result

logger = logging.getLogger(__name__)

router = Router()


@asynccontextmanager
async def typing(bot: Bot, chat_id: int, media_kind: str | None):
    action = ChatAction.TYPING
    if media_kind == "photo":
        action = ChatAction.UPLOAD_PHOTO
    elif media_kind in {"video", "animation"}:
        action = ChatAction.UPLOAD_VIDEO
    stop = asyncio.Event()

    async def keep() -> None:
        while not stop.is_set():
            try:
                await bot.send_chat_action(chat_id, action)
            except Exception as exc:
                logger.debug("chat action failed: %s", type(exc).__name__)
            await asyncio.sleep(4)

    try:
        await bot.send_chat_action(chat_id, action)
    except Exception:
        pass
    task = asyncio.create_task(keep())
    try:
        yield
    finally:
        stop.set()
        task.cancel()


@router.message()
async def handle_message(
    message: Message,
    bot: Bot,
    bot_identity: BotIdentity,
    turns: TurnService,
    stickers: StickerCatalog,
    sticker_cooldown: StickerCooldown,
    anime: AnimeLookup | None = None,
    memory: MemoryService | None = None,
    privacy: PrivacyService | None = None,
    reports: ReportService | None = None,
    watch=None,
    polls=None,
    tarot_spread=None,
    ops_service: OpsService | None = None,
    config: ConfigLoader | None = None,
) -> None:
    if message.from_user is None:
        return
    if str(message.chat.type) not in {"private", "group", "supergroup"}:
        return
    # Other bots are not café guests. Telegram usually hides their messages from
    # bots; if one still arrives, skip the turn and page the alarm chat.
    if message.from_user.is_bot and message.from_user.id != bot_identity.id:
        if ops_service is not None and str(message.chat.type) in {"group", "supergroup"}:
            notice = await ops_service.suspicious_join(
                "foreign_bot",
                chat_id=message.chat.id,
                title=message.chat.title,
                chat_type=str(message.chat.type),
                detail=(
                    f"{message.from_user.first_name or message.from_user.username or 'бот'}"
                    f" ({message.from_user.id})"
                ),
                message_id=message.message_id,
            )
            await send_notice(bot, notice)
        return
    text = message.text or message.caption or ""
    if text.startswith("/"):
        # Unknown commands stay ignored. A command aimed at another bot is ignored.
        _name, target = command_target(text)
        _ = target
        return

    await _maybe_quiet_reaction(message, bot, privacy=privacy, config=config)

    # Show typing/draft before media download + tools so the chat is not dead during waits.
    private = str(message.chat.type) == "private"
    if private:
        from yuko.telegram.presenters.send import show_draft

        await show_draft(bot, message.chat.id, message.message_id or 1, "")
    # Keep delete-rights fresh so flood /moderate Support cases can offer Delete.
    if reports is not None and not private:
        await _refresh_delete_rights(bot, message, reports, bot_identity)
    async with typing(bot, message.chat.id, None):
        prepared = await prepare_media(bot, message)
        cache = recent_media_cache()
        text_for_media = message.text or message.caption or ""
        # Follow-up "на фото ти" may reply to the bot, not the photo — reuse nearby bytes.
        if prepared.kind is None and wants_nearby_media(text_for_media):
            nearby = cache.get(message.chat.id)
            if nearby is not None and nearby.kind is not None:
                prepared = nearby
        elif prepared.kind is not None:
            cache.remember(message.chat.id, prepared)
        request = apply_prepared_media(turn_request_from_message(message, bot=bot_identity), prepared)
        if request.media_kind in {"photo", "video", "animation"}:
            try:
                action = ChatAction.UPLOAD_PHOTO if request.media_kind == "photo" else ChatAction.UPLOAD_VIDEO
                await bot.send_chat_action(message.chat.id, action)
            except Exception:
                pass
        result = await turns.handle(request)

    if result.staff_case is not None and reports is not None:
        await post_staff_case(
            bot=bot,
            reports=reports,
            case=result.staff_case,
            source=message,
            bot_identity=bot_identity,
        )

    lookup = anime.search if anime is not None else None
    await send_turn_result(
        bot=bot,
        message=message,
        result=result,
        catalog=stickers,
        cooldown=sticker_cooldown,
        turns=turns,
        poster_lookup=lookup,
        memory=memory,
        privacy=privacy,
        bot_username=bot_identity.username,
        watch=watch,
        polls=polls,
        tarot=tarot_spread,
    )


async def _maybe_quiet_reaction(
    message: Message,
    bot: Bot,
    *,
    privacy: PrivacyService | None,
    config: ConfigLoader | None,
) -> None:
    """One free reaction for a hello or a thanks. Other lines stay unmarked."""
    if message.from_user is None or message.message_id is None:
        return
    if message.new_chat_members:
        return
    chat_type = str(message.chat.type)
    if chat_type != "private" and not is_cafe_group(chat_type):
        return
    if is_staff_chat(config, message.chat.id):
        return
    if privacy is not None and await privacy.is_opted_out(message.from_user.id):
        return
    reaction = classify_quiet_reaction(message.text or message.caption or "")
    if reaction is None:
        return
    await set_quiet_reaction(
        bot,
        chat_id=message.chat.id,
        message_id=int(message.message_id),
        emoji=reaction.emoji,
    )
