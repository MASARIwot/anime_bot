"""Send a turn result: escaped text, optional sticker, optional poster."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.enums import ChatAction
from aiogram.methods import SendMessage
from aiogram.types import Message

from yuko.domain.turn import TurnResult
from yuko.domain.view import Screen
from yuko.services.memory import MemoryService
from yuko.services.privacy import PrivacyService
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.services.turn import TurnService
from yuko.telegram.presenters.escaping import prepared_text
from yuko.domain.watch import WatchPrompt
from yuko.telegram.presenters.keyboards import force_reply_for, markup_for

logger = logging.getLogger(__name__)


def ephemeral_supported() -> bool:
    fields = SendMessage.model_fields
    return "ephemeral" in fields or "receiver_user_id" in fields


async def try_ephemeral(
    bot: Bot,
    *,
    chat_id: int,
    user_id: int,
    text: str,
    markup,
    thread_id: int | None,
) -> Message | None:
    """Send an ephemeral group message when the Bot API method accepts it."""
    if not ephemeral_supported():
        return None
    kwargs: dict = {"reply_markup": markup}
    if thread_id:
        kwargs["message_thread_id"] = thread_id
    if "receiver_user_id" in SendMessage.model_fields:
        kwargs["receiver_user_id"] = user_id
    if "ephemeral" in SendMessage.model_fields:
        kwargs["ephemeral"] = True
    try:
        return await bot.send_message(chat_id, text, **kwargs)
    except Exception:
        logger.info("Ephemeral send failed for chat %s", chat_id)
        return None


async def send_screen(
    message: Message,
    screen: Screen,
    *,
    bot_username: str = "",
    edit: bool = False,
) -> Message | None:
    body = prepared_text(screen.text, already_html=screen.html)
    markup = markup_for(screen, bot_username=bot_username)
    thread_id = None
    if getattr(message, "is_topic_message", False) and message.message_thread_id:
        thread_id = message.message_thread_id
    kwargs: dict = {"reply_markup": markup}
    if thread_id:
        kwargs["message_thread_id"] = thread_id
    if edit:
        try:
            edited = await message.edit_text(body, reply_markup=markup)
            return edited if isinstance(edited, Message) else message
        except Exception:
            logger.warning("Screen edit failed for chat %s", message.chat.id)
    return await message.answer(body, **kwargs)


async def send_confirmations(
    *,
    bot: Bot,
    message: Message,
    result: TurnResult,
    memory: MemoryService | None,
    privacy: PrivacyService | None,
    bot_username: str,
) -> None:
    if memory is None or not result.confirmations or result.user_id is None:
        return
    thread_id = result.thread_id or None
    group = result.chat_type in {"group", "supergroup"}
    for prompt in result.confirmations:
        if group:
            screen = memory.confirmation_screen(prompt)
            markup = markup_for(screen, bot_username=bot_username)
            sent = await try_ephemeral(
                bot,
                chat_id=message.chat.id,
                user_id=result.user_id,
                text=prepared_text(screen.text, already_html=True),
                markup=markup,
                thread_id=thread_id,
            )
            if sent is None:
                notice = memory.group_confirmation_notice(prompt.language or result.language)
                sent = await send_screen(message, notice, bot_username=bot_username)
        else:
            screen = memory.confirmation_screen(prompt)
            sent = await send_screen(message, screen, bot_username=bot_username)
        if sent is None:
            continue
        await memory.bind_prompt(prompt, sent.message_id)
        if privacy is not None:
            await privacy.record_copy(
                chat_id=message.chat.id,
                message_id=sent.message_id,
                user_id=result.user_id,
                kind="confirmation",
            )
        await memory._pending.set_prompt_message_id(prompt.save_action_id, sent.message_id)


async def _send_prompt_message(
    bot: Bot,
    *,
    chat_id: int,
    text: str,
    markup,
    thread_id: int | None,
    reply_to: int | None = None,
) -> Message | None:
    kwargs: dict = {"reply_markup": markup}
    if thread_id:
        kwargs["message_thread_id"] = thread_id
    if reply_to:
        kwargs["reply_to_message_id"] = reply_to
    try:
        return await bot.send_message(chat_id, text, **kwargs)
    except Exception:
        logger.warning("Watch prompt send failed for chat %s", chat_id)
        return None


async def send_watch_prompt(
    *,
    bot: Bot,
    message: Message,
    prompt: WatchPrompt,
    watch,
    user_id: int | None,
    bot_username: str,
    privacy: PrivacyService | None = None,
) -> None:
    screen = prompt.screen
    body = prepared_text(screen.text, already_html=screen.html)
    markup = markup_for(screen, bot_username=bot_username)
    thread_id = prompt.screen and None
    if getattr(message, "is_topic_message", False) and message.message_thread_id:
        thread_id = message.message_thread_id
    group = str(message.chat.type) in {"group", "supergroup"}
    sent: Message | None = None
    delivered_chat = message.chat.id
    if prompt.private_in_group and group and user_id is not None:
        sent = await try_ephemeral(
            bot,
            chat_id=message.chat.id,
            user_id=user_id,
            text=body,
            markup=markup,
            thread_id=thread_id,
        )
        if sent is None:
            if watch is not None:
                await watch.relocate_prompts(prompt.prompt_ids, user_id)
            sent = await _send_prompt_message(
                bot,
                chat_id=user_id,
                text=body,
                markup=markup,
                thread_id=None,
            )
            delivered_chat = user_id
            notice = prompt.group_notice
            if notice is not None:
                try:
                    await send_screen(message, notice, bot_username=bot_username)
                except Exception:
                    logger.info("Watch group notice failed for chat %s", message.chat.id)
            if sent is None and notice is None:
                fallback = prompt.group_notice
                if fallback is not None:
                    await send_screen(message, fallback, bot_username=bot_username)
        if sent is None:
            return
    else:
        sent = await send_screen(message, screen, bot_username=bot_username)
        delivered_chat = message.chat.id
    if sent is None:
        return
    reply_message_id = None
    if prompt.force_reply is not None:
        force_body = prepared_text(prompt.force_reply.text, already_html=prompt.force_reply.html)
        force_markup = force_reply_for(prompt.force_reply)
        force_thread = thread_id if delivered_chat == message.chat.id else None
        if prompt.private_in_group and group and delivered_chat == message.chat.id and user_id is not None:
            forced = await try_ephemeral(
                bot,
                chat_id=message.chat.id,
                user_id=user_id,
                text=force_body,
                markup=force_markup,
                thread_id=force_thread,
            )
        else:
            forced = await _send_prompt_message(
                bot,
                chat_id=delivered_chat,
                text=force_body,
                markup=force_markup,
                thread_id=force_thread,
                reply_to=message.message_id if delivered_chat == message.chat.id else None,
            )
        if forced is not None:
            reply_message_id = forced.message_id
    if watch is not None:
        await watch.bind_prompts(prompt.button_ids, sent.message_id, prompt.reply_id, reply_message_id)
    if privacy is not None and user_id is not None:
        await privacy.record_copy(
            chat_id=delivered_chat,
            message_id=sent.message_id,
            user_id=user_id,
            kind="watch",
        )


async def send_turn_result(
    *,
    bot: Bot,
    message: Message,
    result: TurnResult,
    catalog: StickerCatalog,
    cooldown: StickerCooldown,
    turns: TurnService,
    poster_lookup=None,
    memory: MemoryService | None = None,
    privacy: PrivacyService | None = None,
    bot_username: str = "",
    watch=None,
) -> None:
    if result.watch_prompt is not None:
        await send_watch_prompt(
            bot=bot,
            message=message,
            prompt=result.watch_prompt,
            watch=watch,
            user_id=result.user_id,
            bot_username=bot_username,
            privacy=privacy,
        )
        return
    if (result.kind == "silence" or not result.messages) and not result.confirmations:
        return

    thread_id = result.thread_id or None
    send_kwargs: dict = {}
    if thread_id:
        send_kwargs["message_thread_id"] = thread_id

    if result.messages:
        mood = result.sticker_mood
        file_id = catalog.file_id_for(mood)
        if file_id and cooldown.allow(message.chat.id):
            try:
                await bot.send_sticker(message.chat.id, file_id, **send_kwargs)
                await asyncio.sleep(0.2)
            except Exception:
                logger.warning("Sticker send failed for chat %s", message.chat.id)

        if result.poster_title and poster_lookup is not None:
            try:
                anime = await poster_lookup(result.poster_title)
            except Exception:
                anime = None
            if anime and anime.get("image_url"):
                caption = prepared_text(
                    f"{anime.get('title')} — {anime.get('score')}",
                    already_html=False,
                )
                if anime.get("trailer_url"):
                    caption += "\n" + prepared_text(str(anime["trailer_url"]), already_html=False)
                caption = caption[:1024]
                try:
                    await bot.send_chat_action(message.chat.id, ChatAction.UPLOAD_PHOTO)
                    await message.answer_photo(anime["image_url"], caption=caption, **send_kwargs)
                except Exception:
                    logger.warning("Poster send failed for chat %s", message.chat.id)

        for outgoing in result.messages:
            if not outgoing.text:
                continue
            body = prepared_text(outgoing.text, already_html=outgoing.html)
            reply_kwargs = dict(send_kwargs)
            if result.screen is not None:
                reply_kwargs["reply_markup"] = markup_for(result.screen, bot_username=bot_username)
            try:
                sent = await message.reply(
                    body,
                    disable_web_page_preview=outgoing.disable_preview,
                    **reply_kwargs,
                )
            except Exception:
                logger.warning("Reply send failed for chat %s", message.chat.id)
                continue
            if result.kind in {"reply", "fallback"} and result.user_id is not None:
                await turns.record_sent_reply(
                    chat_id=message.chat.id,
                    message_id=sent.message_id,
                    user_id=result.user_id,
                    snippet=outgoing.text,
                )

    await send_confirmations(
        bot=bot,
        message=message,
        result=result,
        memory=memory,
        privacy=privacy,
        bot_username=bot_username,
    )
