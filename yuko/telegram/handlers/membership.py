"""Bot membership changes, rights changes, joins, and lifecycle alarms."""

from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.types import ChatJoinRequest, ChatMemberUpdated, Message

from yuko.repositories.chats import ChatRepository
from yuko.services.moderation import JoinBurstTracker
from yuko.services.ops import OpsService, membership_events
from yuko.telegram.context import BotIdentity
from yuko.telegram.notices import send_notice

logger = logging.getLogger(__name__)

router = Router()

_PRESENT = {"member", "administrator", "restricted", "creator"}
_ABSENT = {"left", "kicked"}
_JOIN_BURST = JoinBurstTracker()


def _flags(member: object) -> tuple[str, bool, bool]:
    status = str(getattr(member, "status", "") or "")
    admin = status in {"administrator", "creator"}
    can_delete = status == "creator" or bool(getattr(member, "can_delete_messages", False))
    if status == "administrator" and not bool(getattr(member, "can_delete_messages", False)):
        can_delete = False
    return status, admin, can_delete


def _chat_status(member_status: str) -> str:
    if member_status == "kicked":
        return "kicked"
    if member_status == "left":
        return "left"
    return "active"


def _bot_label(user: object) -> str:
    user_id = getattr(user, "id", None)
    name = getattr(user, "first_name", None) or getattr(user, "username", None) or "бот"
    username = getattr(user, "username", None)
    handle = f" @{username}" if username else ""
    return f"{name}{handle} ({user_id})"


async def _note_joins(
    *,
    bot: Bot,
    ops_service: OpsService,
    chat_id: int,
    title: str | None,
    chat_type: str,
    joined_users: list[object],
    self_id: int,
    message_id: int | None = None,
) -> None:
    if chat_type not in {"group", "supergroup"}:
        return
    human_ids: list[int] = []
    for user in joined_users:
        user_id = int(getattr(user, "id", 0) or 0)
        if user_id and user_id == self_id:
            continue
        if bool(getattr(user, "is_bot", False)):
            notice = await ops_service.suspicious_join(
                "foreign_bot",
                chat_id=chat_id,
                title=title,
                chat_type=chat_type,
                detail=_bot_label(user),
                message_id=message_id,
            )
            await send_notice(bot, notice)
            continue
        if user_id:
            human_ids.append(user_id)
    if human_ids:
        hit = _JOIN_BURST.observe(chat_id, user_ids=tuple(human_ids))
        if hit.should_alert:
            notice = await ops_service.suspicious_join(
                "join_burst",
                chat_id=chat_id,
                title=title,
                chat_type=chat_type,
                detail=f"{hit.count} вступів за хвилину",
                message_id=message_id,
            )
            await send_notice(bot, notice)


@router.my_chat_member()
async def on_my_chat_member(
    event: ChatMemberUpdated,
    bot: Bot,
    chats: ChatRepository,
    ops_service: OpsService,
) -> None:
    chat = event.chat
    chat_type = str(chat.type)
    if chat_type not in {"private", "group", "supergroup"}:
        return
    old_status, old_admin, old_delete = _flags(event.old_chat_member)
    new_status, new_admin, new_delete = _flags(event.new_chat_member)
    existing = await chats.get(chat.id)
    if existing is None:
        await chats.upsert(
            chat_id=chat.id,
            chat_type=chat_type,
            title=chat.title,
            is_forum=bool(getattr(chat, "is_forum", False)),
            status=_chat_status(new_status),
            bot_is_admin=new_admin,
            can_delete_messages=new_delete,
        )
    else:
        await chats.set_membership(
            chat.id,
            status=_chat_status(new_status),
            bot_is_admin=new_admin,
            can_delete_messages=new_delete,
        )
        if existing.chat_type != chat_type or (chat.title and existing.title != chat.title):
            await chats.upsert(
                chat_id=chat.id,
                chat_type=chat_type,
                title=chat.title,
                is_forum=bool(getattr(chat, "is_forum", False)),
                status=_chat_status(new_status),
                bot_is_admin=new_admin,
                can_delete_messages=new_delete,
            )

    events = membership_events(
        old_status=old_status,
        new_status=new_status,
        old_admin=old_admin,
        new_admin=new_admin,
        old_can_delete=old_delete,
        new_can_delete=new_delete,
    )
    for kind in events:
        notice = await ops_service.alarm(
            kind,
            chat_id=chat.id,
            title=chat.title,
            chat_type=chat_type,
        )
        await send_notice(bot, notice)
    _ = _PRESENT
    _ = logger


@router.message(F.new_chat_members)
async def on_new_chat_members(
    message: Message,
    bot: Bot,
    ops_service: OpsService,
    bot_identity: BotIdentity,
) -> None:
    members = list(message.new_chat_members or [])
    await _note_joins(
        bot=bot,
        ops_service=ops_service,
        chat_id=message.chat.id,
        title=message.chat.title,
        chat_type=str(message.chat.type),
        joined_users=members,
        self_id=bot_identity.id,
        message_id=message.message_id,
    )


@router.chat_member()
async def on_chat_member(
    event: ChatMemberUpdated,
    bot: Bot,
    ops_service: OpsService,
    bot_identity: BotIdentity,
) -> None:
    """Other members' joins. Telegram delivers this only when the bot is admin."""
    chat = event.chat
    chat_type = str(chat.type)
    if chat_type not in {"group", "supergroup"}:
        return
    old_status = str(getattr(event.old_chat_member, "status", "") or "")
    new_status = str(getattr(event.new_chat_member, "status", "") or "")
    if not (new_status in _PRESENT and old_status in _ABSENT):
        return
    user = getattr(event.new_chat_member, "user", None)
    if user is None:
        return
    await _note_joins(
        bot=bot,
        ops_service=ops_service,
        chat_id=chat.id,
        title=chat.title,
        chat_type=chat_type,
        joined_users=[user],
        self_id=bot_identity.id,
    )


@router.chat_join_request()
async def on_chat_join_request(
    event: ChatJoinRequest,
    bot: Bot,
    ops_service: OpsService,
    bot_identity: BotIdentity,
) -> None:
    user = event.from_user
    if user is None or not user.is_bot or user.id == bot_identity.id:
        return
    chat = event.chat
    notice = await ops_service.suspicious_join(
        "bot_join_request",
        chat_id=chat.id,
        title=chat.title,
        chat_type=str(chat.type),
        detail=_bot_label(user),
    )
    await send_notice(bot, notice)
    try:
        await bot.decline_chat_join_request(chat.id, user.id)
    except Exception:
        logger.info("Could not decline bot join request in chat %s", chat.id)
