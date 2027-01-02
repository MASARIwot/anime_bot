"""Send a turn result: escaped text, optional sticker, optional poster."""

from __future__ import annotations

import asyncio
import logging
import re

from aiogram import Bot
from aiogram.enums import ChatAction, ParseMode
from aiogram.methods import SendMessage
from pathlib import Path

from aiogram.types import EphemeralMessageParameters, FSInputFile, Message

from yuko.domain.view import RichDocument
from yuko.telegram.presenters.rich import rich_message_for

from yuko.domain.turn import TurnResult
from yuko.integrations.mikai import localize_poster_credit
from yuko.domain.view import Screen
from yuko.i18n import catalog as strings
from yuko.services.memory import MemoryService
from yuko.services.privacy import PrivacyService
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.services.poster_ask import (
    claims_cannot_attach_art,
    claims_official_art,
    honest_art_reply_text,
)
from yuko.services.turn import TurnService
from yuko.telegram.presenters.escaping import prepared_text
from yuko.domain.poll import PollPrompt
from yuko.domain.watch import WatchPrompt
from yuko.telegram.presenters.keyboards import force_reply_for, markup_for
from yuko.telegram.presenters.text_layout import TEXT_LAYOUT
from yuko.domain.text_limits import CAPTION_LIMIT, MESSAGE_LIMIT

logger = logging.getLogger(__name__)


DRAFT_MIN_CHARS = 280
_POSTER_CLAIM = re.compile(
    r"(?im)^(?:here'?s|here is|ось)\s+(?:the\s+)?(?:офіційн\w*\s+|official\s+)?(?:poster|постер|арт|art)\b.*$",
)


def ephemeral_supported() -> bool:
    return "ephemeral_message_parameters" in SendMessage.model_fields


def stored_message_id(sent: Message) -> int:
    ephemeral_id = getattr(sent, "ephemeral_message_id", None)
    if ephemeral_id:
        return int(ephemeral_id)
    return int(sent.message_id)


async def try_ephemeral(
    bot: Bot,
    *,
    chat_id: int,
    user_id: int,
    text: str,
    markup,
    thread_id: int | None,
    document: RichDocument | None = None,
) -> Message | None:
    """Send a private group view. A missing API must not publish it to the group."""
    if not ephemeral_supported():
        return None
    params = EphemeralMessageParameters(receiver_user_id=user_id)
    kwargs: dict = {"reply_markup": markup, "ephemeral_message_parameters": params}
    if thread_id:
        kwargs["message_thread_id"] = thread_id
    if document is not None:
        try:
            return await bot.send_rich_message(
                chat_id,
                rich_message_for(document),
                **kwargs,
            )
        except Exception:
            logger.info("Ephemeral rich send failed for chat %s", chat_id)
    try:
        return await bot.send_message(chat_id, text, **kwargs)
    except Exception:
        logger.info("Ephemeral send failed for chat %s", chat_id)
        return None


async def send_dm_screen(
    bot: Bot,
    *,
    user_id: int,
    screen: Screen,
    bot_username: str = "",
) -> Message | None:
    """Deliver a personal screen to the direct chat. A closed DM stays closed."""
    body = prepared_text(screen.text, already_html=screen.html)
    markup = markup_for(screen, bot_username=bot_username)
    kwargs: dict = {"reply_markup": markup, "parse_mode": ParseMode.HTML}
    if screen.disable_preview:
        kwargs["disable_web_page_preview"] = True
    try:
        return await bot.send_message(user_id, body, **kwargs)
    except Exception:
        logger.info("Direct-chat send failed for user %s", user_id)
        return None


async def show_draft(bot: Bot, chat_id: int, draft_id: int, text: str = "", thread_id: int | None = None) -> None:
    """Private draft preview. Empty text shows the thinking placeholder."""
    if draft_id == 0:
        draft_id = 1
    kwargs: dict = {}
    if thread_id:
        kwargs["message_thread_id"] = thread_id
    try:
        await bot.send_message_draft(chat_id, draft_id, text=text or None, **kwargs)
    except Exception:
        logger.info("Draft preview failed for chat %s", chat_id)


async def _send_rich_or_html(
    bot: Bot | None,
    *,
    chat_id: int,
    screen: Screen,
    body: str,
    markup,
    thread_id: int | None,
    fallback,
) -> Message | None:
    if bot is not None and screen.rich is not None:
        kwargs: dict = {"reply_markup": markup}
        if thread_id:
            kwargs["message_thread_id"] = thread_id
        try:
            return await bot.send_rich_message(chat_id, rich_message_for(screen.rich), **kwargs)
        except Exception:
            logger.info("Rich message fell back to HTML for chat %s", chat_id)
    return await fallback()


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
    if screen.disable_preview:
        kwargs["disable_web_page_preview"] = True
    if edit:
        try:
            if screen.rich is not None:
                edited = await message.edit_text(body, reply_markup=markup, rich_message=rich_message_for(screen.rich))
            else:
                edited = await message.edit_text(body, reply_markup=markup)
            return edited if isinstance(edited, Message) else message
        except Exception:
            try:
                edited = await message.edit_text(body, reply_markup=markup)
                return edited if isinstance(edited, Message) else message
            except Exception:
                logger.warning("Screen edit failed for chat %s", message.chat.id)

    async def fallback() -> Message:
        return await message.answer(body, parse_mode=ParseMode.HTML, **kwargs)

    bot = getattr(message, "bot", None)
    sent = await _send_rich_or_html(
        bot,
        chat_id=message.chat.id,
        screen=screen,
        body=body,
        markup=markup,
        thread_id=thread_id,
        fallback=fallback,
    )
    return sent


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
        delivered_chat = message.chat.id
        private_prompt = False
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
                document=screen.rich,
            )
            if sent is not None:
                private_prompt = True
            else:
                binding = await memory.prompt_binding(prompt)
                await memory.relocate_prompt(prompt, result.user_id)
                sent = await send_dm_screen(
                    bot,
                    user_id=result.user_id,
                    screen=screen,
                    bot_username=bot_username,
                )
                if sent is not None:
                    delivered_chat = result.user_id
                    private_prompt = True
                else:
                    if binding is not None:
                        await memory.relocate_prompt(prompt, binding[0], binding[1])
                if sent is None and memory.claim_group_confirmation_notice(result.user_id):
                    notice = memory.group_confirmation_notice(prompt.language or result.language)
                    try:
                        sent = await send_screen(message, notice, bot_username=bot_username)
                    except Exception:
                        logger.info("Group memory notice failed for chat %s", message.chat.id)
                        sent = None
                    if sent is None:
                        memory.release_group_confirmation_notice(result.user_id)
        else:
            screen = memory.confirmation_screen(prompt)
            sent = await send_screen(message, screen, bot_username=bot_username)
            private_prompt = sent is not None
        if sent is None:
            continue
        if private_prompt:
            await memory.bind_prompt(prompt, stored_message_id(sent))
            await memory._pending.set_prompt_message_id(prompt.save_action_id, stored_message_id(sent))
        if privacy is not None:
            await privacy.record_copy(
                chat_id=delivered_chat,
                message_id=stored_message_id(sent),
                user_id=result.user_id,
                kind="confirmation",
            )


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
            document=screen.rich,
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
            reply_message_id = stored_message_id(forced)
    if watch is not None:
        await watch.bind_prompts(prompt.button_ids, stored_message_id(sent), prompt.reply_id, reply_message_id)
    if privacy is not None and user_id is not None:
        await privacy.record_copy(
            chat_id=delivered_chat,
            message_id=stored_message_id(sent),
            user_id=user_id,
            kind="watch",
        )


async def send_poll_prompt(
    *,
    bot: Bot,
    message: Message,
    prompt: PollPrompt,
    polls,
    user_id: int | None,
    bot_username: str,
    privacy: PrivacyService | None = None,
    photo_url: str | None = None,
    poster_lookup=None,
) -> None:
    screen = prompt.screen
    photo = photo_url or prompt.photo_url
    sent = None
    if photo:
        body = TEXT_LAYOUT.caption(screen.text, html=screen.html)
        markup = markup_for(screen, bot_username=bot_username)
        try:
            sent = await message.answer_photo(
                photo,
                caption=body,
                parse_mode=ParseMode.HTML,
                reply_markup=markup,
            )
        except Exception:
            logger.warning("Poll photo send failed for chat %s", message.chat.id)
            sent = None
        if sent is None and poster_lookup is not None and prompt.photo_title:
            try:
                anime = await poster_lookup(prompt.photo_title)
            except Exception:
                anime = None
            image_url = (anime or {}).get("image_url")
            if image_url:
                try:
                    sent = await message.answer_photo(
                        image_url,
                        caption=body,
                        parse_mode=ParseMode.HTML,
                        reply_markup=markup,
                    )
                except Exception:
                    logger.warning("Poll photo lookup send failed for chat %s", message.chat.id)
                    sent = None
    if sent is None:
        sent = await send_screen(message, screen, bot_username=bot_username)
    if sent is None:
        return
    reply_message_id = None
    if prompt.force_reply is not None:
        force_body = prepared_text(prompt.force_reply.text, already_html=prompt.force_reply.html)
        force_markup = force_reply_for(prompt.force_reply)
        try:
            forced = await message.answer(force_body, reply_markup=force_markup)
            if forced is not None:
                reply_message_id = stored_message_id(forced)
        except Exception:
            logger.info("Poll force reply failed for chat %s", message.chat.id)
    if polls is not None:
        await polls.bind_prompts(prompt.prompt_ids, stored_message_id(sent), prompt.reply_id, reply_message_id)
    if privacy is not None and user_id is not None:
        await privacy.record_copy(
            chat_id=message.chat.id,
            message_id=stored_message_id(sent),
            user_id=user_id,
            kind="poll",
        )


def honest_poster_text(text: str, *, language: str) -> str:
    """Drop false 'here's the poster' claims and add a short unavailable notice."""
    notice = strings(language).POSTER_UNAVAILABLE
    cleaned = _POSTER_CLAIM.sub("", text or "").strip()
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if not cleaned:
        return notice
    if notice.lower() in cleaned.lower():
        return cleaned
    return f"{cleaned}\n\n{notice}"


async def _send_poster(
    *,
    bot: Bot,
    message: Message,
    result: TurnResult,
    poster_lookup,
) -> bool:
    """Send a poster photo when possible. Returns True if a photo went out."""
    if not result.poster_title and not result.poster_url:
        return False
    anime: dict | None = None
    image_url = result.poster_url
    if image_url:
        anime = {
            "title": result.poster_title or "",
            "score": "",
            "image_url": image_url,
            "trailer_url": None,
        }
    elif poster_lookup is not None and result.poster_title:
        try:
            anime = await poster_lookup(result.poster_title)
        except Exception:
            anime = None
        image_url = (anime or {}).get("image_url")
    if not anime or not image_url:
        return False
    title = (result.poster_caption or "").strip() or anime.get("title") or result.poster_title or ""
    score = anime.get("score")
    caption_bits = [str(title)]
    if score not in (None, "", "N/A"):
        caption_bits.append(str(score))
    plain = " — ".join(caption_bits)
    credit = (result.poster_credit or "").strip() or str(anime.get("poster_credit") or "").strip()
    if credit:
        plain += "\n" + localize_poster_credit(credit, result.language)
    if anime.get("trailer_url"):
        plain += "\n" + str(anime["trailer_url"])
    caption = TEXT_LAYOUT.caption(plain, html=False, autolink=False)
    try:
        await bot.send_chat_action(message.chat.id, ChatAction.UPLOAD_PHOTO)
        await message.answer_photo(
            image_url,
            caption=caption,
            parse_mode=ParseMode.HTML,
        )
        return True
    except Exception:
        logger.warning("Poster send failed for chat %s", message.chat.id)
        return False


def reply_parts(text: str, *, html: bool, private: bool, caption: bool) -> list[str]:
    """A DM reply splits into Telegram-sized parts; a group reply stays one part.

    With ``caption`` the first part fits a photo caption.
    """
    first_limit = CAPTION_LIMIT if caption else MESSAGE_LIMIT
    if private:
        return TEXT_LAYOUT.split(text, html=html, first_limit=first_limit) or [""]
    return [TEXT_LAYOUT.fit(text, html=html, limit=first_limit)]


def _markup_on_last(markup, *, last: bool) -> dict:
    if markup is not None and last:
        return {"reply_markup": markup}
    return {}


async def _send_follow_up_parts(
    message: Message,
    parts: list[str],
    *,
    markup,
    disable_preview: bool,
) -> list[Message]:
    """Send the rest of a split reply in order; buttons ride on the last part."""
    sent: list[Message] = []
    for index, part in enumerate(parts):
        last = index == len(parts) - 1
        try:
            sent.append(
                await message.answer(
                    part,
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=disable_preview,
                    reply_markup=markup if last else None,
                )
            )
        except Exception:
            logger.warning("Reply part %s send failed for chat %s", index + 2, message.chat.id)
            break
    return sent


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
    polls=None,
    tarot=None,
) -> None:
    if result.poll_prompt is not None:
        await send_poll_prompt(
            bot=bot,
            message=message,
            prompt=result.poll_prompt,
            polls=polls,
            user_id=result.user_id,
            bot_username=bot_username,
            privacy=privacy,
            photo_url=result.poster_url or result.poll_prompt.photo_url,
            poster_lookup=poster_lookup,
        )
        return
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
    if (
        (result.kind == "silence" or result.kind == "flood_alert" or not result.messages)
        and not result.confirmations
    ):
        return

    # Bot.send_* needs the topic; Message shortcuts already add it for topic messages.
    thread_id = result.thread_id or None
    bot_thread: dict = {}
    if thread_id:
        bot_thread["message_thread_id"] = thread_id

    if result.messages:
        mood = result.sticker_mood
        file_id = catalog.file_id_for(mood)
        if file_id and cooldown.allow(message.chat.id):
            try:
                await bot.send_sticker(message.chat.id, file_id, **bot_thread)
                await asyncio.sleep(0.2)
            except Exception:
                logger.warning("Sticker send failed for chat %s", message.chat.id)

        poster_expected = bool(result.poster_title or result.poster_url)
        poster_sent = False
        if poster_expected:
            poster_sent = await _send_poster(
                bot=bot,
                message=message,
                result=result,
                poster_lookup=poster_lookup,
            )

        private = result.chat_type == "private" or str(message.chat.type) == "private"
        markup = markup_for(result.screen, bot_username=bot_username) if result.screen is not None else None
        for outgoing in result.messages:
            if not outgoing.text:
                continue
            text = outgoing.text
            if poster_expected and not poster_sent:
                text = honest_poster_text(text, language=result.language)
                if claims_official_art(text) or claims_cannot_attach_art(text):
                    text = honest_art_reply_text(
                        text,
                        unavailable=strings(result.language).POSTER_UNAVAILABLE,
                    )
            elif not poster_sent and (
                claims_official_art(text) or claims_cannot_attach_art(text)
            ):
                text = honest_art_reply_text(
                    text,
                    unavailable=strings(result.language).POSTER_UNAVAILABLE,
                )
            elif poster_sent and claims_cannot_attach_art(text):
                text = honest_art_reply_text(text, unavailable="", drop_claims=False)
                if not text.strip():
                    text = "Here." if result.language == "en" else "Ось."
            photo_path = outgoing.photo_path
            has_photo = bool(photo_path and Path(photo_path).is_file())
            parts = reply_parts(text, html=outgoing.html, private=private, caption=has_photo)
            if private and len(text) >= DRAFT_MIN_CHARS and not photo_path:
                await show_draft(
                    bot,
                    message.chat.id,
                    message.message_id or 1,
                    parts[0],
                    thread_id,
                )
            sent_messages: list[Message] = []
            try:
                if has_photo:
                    sent = await message.reply_photo(
                        FSInputFile(photo_path),
                        caption=parts[0],
                        parse_mode=ParseMode.HTML,
                        **_markup_on_last(markup, last=len(parts) == 1),
                    )
                elif result.screen is not None and result.screen.rich is not None:
                    sent = await send_screen(message, result.screen, bot_username=bot_username)
                    if sent is None:
                        continue
                    parts = parts[:1]
                else:
                    sent = await message.reply(
                        parts[0],
                        parse_mode=ParseMode.HTML,
                        disable_web_page_preview=outgoing.disable_preview,
                        **_markup_on_last(markup, last=len(parts) == 1),
                    )
                sent_messages = [sent]
            except Exception:
                logger.warning("Reply send failed for chat %s", message.chat.id)
                if not photo_path:
                    continue
                parts = reply_parts(text, html=outgoing.html, private=private, caption=False)
                try:
                    sent = await message.reply(
                        parts[0],
                        parse_mode=ParseMode.HTML,
                        disable_web_page_preview=True,
                        **_markup_on_last(markup, last=len(parts) == 1),
                    )
                except Exception:
                    logger.warning("Reply send failed for chat %s", message.chat.id)
                    continue
                sent_messages = [sent]
            sent_messages += await _send_follow_up_parts(
                message,
                parts[1:],
                markup=markup,
                disable_preview=outgoing.disable_preview,
            )
            if result.tarot_prompt is not None and tarot is not None:
                await tarot.bind(result.tarot_prompt.action_id, stored_message_id(sent_messages[0]))
            if result.kind in {"reply", "fallback"} and result.user_id is not None:
                for delivered in sent_messages:
                    await turns.record_sent_reply(
                        chat_id=message.chat.id,
                        message_id=delivered.message_id,
                        user_id=result.user_id,
                        snippet=text,
                        reply_context=outgoing.reply_context,
                    )

    await send_confirmations(
        bot=bot,
        message=message,
        result=result,
        memory=memory,
        privacy=privacy,
        bot_username=bot_username,
    )
