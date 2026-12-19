"""Bot membership changes, rights changes, joins, and lifecycle alarms."""

from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.types import ChatJoinRequest, ChatMemberUpdated, Message

from yuko.domain.cafe import JoinedPerson, JoinNote
from yuko.repositories.chats import ChatRepository
from yuko.services.cafe_quiet import JoinGreetingLog, humans_to_greet, is_cafe_group, is_staff_chat
from yuko.services.moderation import JOIN_BURST_THRESHOLD, JoinBurstTracker
from yuko.services.ops import OpsService, membership_events
from yuko.settings import ConfigLoader
from yuko.telegram.context import BotIdentity, thread_id_of
from yuko.telegram.notices import send_notice
from yuko.telegram.presenters.join import send_join_greeting

logger = logging.getLogger(__name__)

router = Router()

_PRESENT = {"member", "administrator", "restricted", "creator"}
_ABSENT = {"left", "kicked"}
_JOIN_BURST = JoinBurstTracker()
_JOIN_GREETS = JoinGreetingLog()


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


def reset_join_watch() -> None:
    """Clear process-local join burst and greeting memory. Tests only."""
    global _JOIN_BURST, _JOIN_GREETS
    _JOIN_BURST = JoinBurstTracker()
    _JOIN_GREETS = JoinGreetingLog()


def _bot_label(user: object) -> str:
    user_id = getattr(user, "id", None)
    name = getattr(user, "first_name", None) or getattr(user, "username", None) or "бот"
    username = getattr(user, "username", None)
    handle = f" @{username}" if username else ""
    return f"{name}{handle} ({user_id})"


def _joined_person(user: object) -> JoinedPerson | None:
    user_id = int(getattr(user, "id", 0) or 0)
    if user_id <= 0:
        return None
    return JoinedPerson(
        user_id=user_id,
        first_name=str(getattr(user, "first_name", "") or ""),
        is_bot=bool(getattr(user, "is_bot", False)),
        username=getattr(user, "username", None),
    )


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
) -> JoinNote:
    if not is_cafe_group(chat_type):
        return JoinNote(humans=(), burst=False, burst_count=0)
    humans: list[JoinedPerson] = []
    human_ids: list[int] = []
    for user in joined_users:
        person = _joined_person(user)
        if person is None:
            continue
        if person.user_id == self_id:
            continue
        if person.is_bot:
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
        humans.append(person)
        human_ids.append(person.user_id)
    burst = False
    burst_count = 0
    if human_ids:
        hit = _JOIN_BURST.observe(chat_id, user_ids=tuple(human_ids))
        burst_count = hit.count
        burst = hit.should_alert or hit.count >= JOIN_BURST_THRESHOLD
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
    return JoinNote(humans=tuple(humans), burst=burst, burst_count=burst_count)


async def _greet_human_joins(
    *,
    bot: Bot,
    chat_id: int,
    chat_type: str,
    note: JoinNote,
    self_id: int,
    config: ConfigLoader | None,
    thread_id: int | None = None,
) -> None:
    if not is_cafe_group(chat_type) or is_staff_chat(config, chat_id):
        return
    for person in humans_to_greet(note.humans, self_id=self_id, burst=note.burst):
        if not _JOIN_GREETS.claim(chat_id, person.user_id):
            continue
        await send_join_greeting(
            bot,
            chat_id=chat_id,
            person=person,
            thread_id=thread_id,
            language="uk",
        )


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
    config: ConfigLoader | None = None,
) -> None:
    members = list(message.new_chat_members or [])
    note = await _note_joins(
        bot=bot,
        ops_service=ops_service,
        chat_id=message.chat.id,
        title=message.chat.title,
        chat_type=str(message.chat.type),
        joined_users=members,
        self_id=bot_identity.id,
        message_id=message.message_id,
    )
    thread_id = thread_id_of(message) or None
    await _greet_human_joins(
        bot=bot,
        chat_id=message.chat.id,
        chat_type=str(message.chat.type),
        note=note,
        self_id=bot_identity.id,
        config=config,
        thread_id=thread_id,
    )


@router.chat_member()
async def on_chat_member(
    event: ChatMemberUpdated,
    bot: Bot,
    ops_service: OpsService,
    bot_identity: BotIdentity,
    config: ConfigLoader | None = None,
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
    note = await _note_joins(
        bot=bot,
        ops_service=ops_service,
        chat_id=chat.id,
        title=chat.title,
        chat_type=chat_type,
        joined_users=[user],
        self_id=bot_identity.id,
    )
    await _greet_human_joins(
        bot=bot,
        chat_id=chat.id,
        chat_type=chat_type,
        note=note,
        self_id=bot_identity.id,
        config=config,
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
