"""Bot membership changes, rights changes, and lifecycle alarms."""

from __future__ import annotations

import logging

from aiogram import Bot, Router
from aiogram.types import ChatMemberUpdated

from yuko.repositories.chats import ChatRepository
from yuko.services.ops import OpsService, membership_events
from yuko.telegram.notices import send_notice

logger = logging.getLogger(__name__)

router = Router()

_PRESENT = {"member", "administrator", "restricted", "creator"}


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
