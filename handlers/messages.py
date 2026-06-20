import asyncio
import random
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

import aiohttp
from aiogram import Bot, Router
from aiogram.enums import ChatAction
from aiogram.types import Message

from config import (
    BOT_REPLY_COOLDOWN_SECONDS,
    BOT_TOKEN,
    OPT_OUT_USERS,
    RANDOM_REPLY_CHANCE,
    STICKER_COOLDOWN_SECONDS,
    STICKERS,
)
from services.anime import enrich_context, search_anime
from services.llm import ask_yuko, ask_yuko_about_image
from services.memory import append_chat_log, format_chat_log
from services.moderation import can_nudge, get_moderation_nudge

router = Router()

# {chat_id: datetime} — last time bot sent a sticker
_last_sticker: dict[int, datetime] = {}
# {chat_id: datetime} — last time bot sent any reply
_last_reply: dict[int, datetime] = {}
# {message_id: context_snippet} — track bot's own messages for reply threading
_bot_messages: dict[int, str] = {}

TRIGGER_KEYWORDS = [
    # Ukrainian
    "аніме",
    "дивитись",
    "серія",
    "серіал",
    "манга",
    "рекомендуй",
    "порадь",
    "каву",
    "меню",
    "напій",
    "замовити",
    "чай",
    "що взяти",
    "що випити",
    "вже подивився",
    "вже подивилась",
    "дропнув",
    "дропнула",
    "10 з 10",
    "шедевр",
    "мотлох",
    # English fallback
    "anime",
    "watch",
    "episode",
    "manga",
    "recommend",
    "coffee",
    "menu",
    "drink",
    "order",
    "tea",
    "anyone seen",
    "just finished",
    "dropped",
    "10/10",
    "mid",
    "google",
    "search",
    "news",
    "latest",
    "гугл",
    "пошукай",
    "новини",
]

COFFEE_KEYWORDS = [
    "menu",
    "coffee",
    "drink",
    "order",
    "recommend",
    "what's good",
    "tea",
    "matcha",
    "latte",
]
ANIME_IMAGE_KEYWORDS = [
    "аніме",
    "anime",
    "манга",
    "manga",
    "сері",
    "епізод",
    "episode",
    "дивит",
    "watch",
    "season",
    "сезон",
    "дроп",
    "recommend anime",
]
NAME_ONLY_PATTERNS = {
    "юко",
    "yuko",
    "yoko",
    "юка",
    "йоко",
    "привіт юко",
    "юко привіт",
    "hi yuko",
    "hey yuko",
    "hello yuko",
}
VISION_INTENT_KEYWORDS = [
    "що на фото",
    "що на фотці",
    "що це на фото",
    "опиши фото",
    "опиши картинку",
    "що на картинці",
    "що тут зображено",
    "що це",
    "що думаєш про це фото",
    "what is in this image",
    "what is in this photo",
    "describe the image",
    "describe this photo",
]
VISION_REPLY_FOLLOWUPS = [
    "що скажеш",
    "як тобі",
    "що думаєш",
    "ну як",
    "і що це",
    "що це",
    "what do you think",
    "how is it",
    "what is this",
    "what do you see",
]


def _media_marker(message: Message) -> str:
    """Return a short media marker for non-text payloads."""
    if message.photo:
        return "[photo]"
    if message.video:
        return "[video]"
    if message.animation:
        return "[animation]"
    if message.document:
        return "[document]"
    if message.audio:
        return "[audio]"
    if message.voice:
        return "[voice message]"
    if message.sticker:
        return "[sticker]"
    return ""


def _extract_message_text(message: Message) -> str:
    """Return best-effort text for normal, captioned and forwarded messages."""
    base_text = (message.text or message.caption or "").strip()
    marker = _media_marker(message)

    if marker and base_text:
        base_text = f"{marker} {base_text}"
    elif marker and not base_text:
        base_text = marker
    elif not base_text:
        return ""

    # If message was forwarded, include a compact marker so LLM can reason about references like
    # "what do you think about this?" right after a forward.
    if getattr(message, "forward_origin", None):
        origin = message.forward_origin
        origin_label = "Forwarded"

        # Build a readable source label from available forward origin metadata.
        if hasattr(origin, "sender_user") and origin.sender_user:
            src = origin.sender_user.first_name or "user"
            origin_label = f"Forwarded from {src}"
        elif hasattr(origin, "sender_user_name") and origin.sender_user_name:
            origin_label = f"Forwarded from {origin.sender_user_name}"
        elif hasattr(origin, "chat") and origin.chat:
            src = origin.chat.title or origin.chat.username or "chat"
            origin_label = f"Forwarded from {src}"
        elif hasattr(origin, "author_signature") and origin.author_signature:
            origin_label = f"Forwarded from {origin.author_signature}"

        return f"[{origin_label}] {base_text}"

    return base_text


def _extract_reply_context(message: Message) -> str:
    """Extract text from replied message so follow-up prompts can reference it."""
    if not message.reply_to_message:
        return ""

    replied_text = _extract_message_text(message.reply_to_message)
    if not replied_text:
        return ""

    return f"[User replied to message: '{replied_text[:500]}']"


def _should_reply(message: Message, bot_id: int) -> tuple[bool, str]:
    """Returns (should_reply, context_string)"""
    text = _extract_message_text(message)
    lower = text.lower()

    # always reply if directly replied to bot's message
    if message.reply_to_message and message.reply_to_message.from_user.id == bot_id:
        ctx = _bot_messages.get(message.reply_to_message.message_id, "")
        return True, f"[User replied to your message: '{ctx}']"

    # always reply if @mentioned
    entities = list(message.entities or []) + list(message.caption_entities or [])
    if entities:
        for entity in entities:
            if entity.type == "mention":
                return True, ""

    # always reply if addressed by name directly (no cooldown)
    if "yuko" in lower or "юко" in lower:
        return True, "direct"

    # random chime-in on other trigger keywords, with cooldown
    has_trigger = any(kw in lower for kw in TRIGGER_KEYWORDS)
    if has_trigger:
        last = _last_reply.get(message.chat.id)
        if not last or datetime.now() - last > timedelta(
            seconds=BOT_REPLY_COOLDOWN_SECONDS
        ):
            return True, ""

    return False, ""


def _can_send_sticker(chat_id: int) -> bool:
    last = _last_sticker.get(chat_id)
    if not last or datetime.now() - last > timedelta(seconds=STICKER_COOLDOWN_SECONDS):
        _last_sticker[chat_id] = datetime.now()
        return True
    return False


def _should_send_anime_image(message_text: str, anime_context: str | None) -> bool:
    """Send poster only for anime-related requests to avoid false matches like Юко -> Yuki."""
    lower = " ".join((message_text or "").lower().strip().split())

    # Hard block for direct-name-only pings.
    if lower in NAME_ONLY_PATTERNS:
        return False

    if any(kw in lower for kw in ANIME_IMAGE_KEYWORDS):
        return True

    if anime_context and (
        "[Live anime data from Jikan API" in anime_context
        or "[Live currently-airing anime from Jikan API" in anime_context
    ):
        return True

    return False


def _is_name_only_ping(message_text: str) -> bool:
    lower = " ".join((message_text or "").lower().strip().split())
    return lower in NAME_ONLY_PATTERNS


def _wants_image_analysis(message_text: str, message: Message) -> bool:
    lower = " ".join((message_text or "").lower().strip().split())
    if any(keyword in lower for keyword in VISION_INTENT_KEYWORDS):
        return True

    if message.reply_to_message and (
        message.reply_to_message.photo or _is_image_document(message.reply_to_message)
    ):
        if any(keyword in lower for keyword in VISION_REPLY_FOLLOWUPS):
            return True
        question_markers = [
            "?",
            "що",
            "what",
            "це",
            "this",
            "photo",
            "image",
            "картин",
            "фото",
        ]
        return any(marker in lower for marker in question_markers)

    return False


def _is_image_document(message: Message) -> bool:
    return bool(
        message.document
        and message.document.mime_type
        and message.document.mime_type.startswith("image/")
    )


async def _download_telegram_file(bot: Bot, file_id: str) -> tuple[bytes, str] | None:
    telegram_file = await bot.get_file(file_id)
    if not telegram_file.file_path:
        return None

    file_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{telegram_file.file_path}"
    async with aiohttp.ClientSession() as session:
        async with session.get(file_url) as response:
            response.raise_for_status()
            data = await response.read()

    file_path = telegram_file.file_path.lower()
    if file_path.endswith(".png"):
        mime_type = "image/png"
    elif file_path.endswith(".webp"):
        mime_type = "image/webp"
    else:
        mime_type = "image/jpeg"

    return data, mime_type


async def _extract_target_image(bot: Bot, message: Message) -> tuple[bytes, str] | None:
    if message.photo:
        return await _download_telegram_file(bot, message.photo[-1].file_id)

    if _is_image_document(message):
        result = await _download_telegram_file(bot, message.document.file_id)
        if result and message.document.mime_type:
            return result[0], message.document.mime_type
        return result

    replied = message.reply_to_message
    if not replied:
        return None

    if replied.photo:
        return await _download_telegram_file(bot, replied.photo[-1].file_id)

    if _is_image_document(replied):
        result = await _download_telegram_file(bot, replied.document.file_id)
        if result and replied.document.mime_type:
            return result[0], replied.document.mime_type
        return result

    return None


@asynccontextmanager
async def typing(bot: Bot, chat_id: int):
    """Show typing indicator continuously until the context exits."""
    stop = asyncio.Event()

    async def _keep_typing():
        while not stop.is_set():
            try:
                await bot.send_chat_action(chat_id, ChatAction.TYPING)
                print(f"[typing] sent to chat {chat_id}")
            except Exception as e:
                print(f"[typing] error: {e}")
            await asyncio.sleep(4)

    # fire immediately before LLM call
    await bot.send_chat_action(chat_id, ChatAction.TYPING)
    task = asyncio.create_task(_keep_typing())
    try:
        yield
    finally:
        stop.set()
        task.cancel()


@router.message()
async def handle_message(message: Message, bot: Bot):
    message_text = _extract_message_text(message)
    if not message_text:
        return

    user_id = message.from_user.id
    bot_info = await bot.get_me()
    username = message.from_user.first_name or f"user{user_id}"

    # moderation check
    nudge = await get_moderation_nudge(message_text, username)
    if nudge and can_nudge(user_id):
        print(f"Sending nudge to user {user_id} in chat {message.chat.id}")
        await message.reply(nudge)
        if random.random() >= 0.7:
            await message.answer_sticker(STICKERS["kso"])
        return

    # privacy filter — opted-out users are invisible to Yuko entirely
    if user_id in OPT_OUT_USERS:
        return

    # log to group chat log only for users who haven't opted out
    append_chat_log(message.chat.id, username, message_text)

    should_reply, context = _should_reply(message, bot_info.id)
    if not should_reply:
        print(
            f"Not replying to message {message.message_id} in chat {message.chat.id} - no triggers or mentions"
        )
        return

    # call LLM — show typing indicator while waiting
    chat_context = format_chat_log(message.chat.id)
    anime_context = await enrich_context(message_text)
    reply_context = _extract_reply_context(message)
    direct_ping_context = ""
    if context == "direct" and _is_name_only_ping(message_text):
        direct_ping_context = (
            "[Direct ping only: user is addressing you by name. "
            "Respond with a short friendly check-in and do not mention any anime title unless explicitly asked.]"
        )

    full_context = "\n\n".join(
        filter(
            None,
            [chat_context, anime_context, context, reply_context, direct_ping_context],
        )
    )

    vision_target = None
    if _wants_image_analysis(message_text, message):
        vision_target = await _extract_target_image(bot, message)

    async with typing(bot, message.chat.id):
        if vision_target:
            image_bytes, mime_type = vision_target
            vision_context = "\n\n".join(
                filter(
                    None,
                    [
                        full_context,
                        "[User explicitly asked about an image. Analyze the image directly.] ",
                    ],
                )
            )
            reply = await ask_yuko_about_image(
                message_text, user_id, image_bytes, mime_type, vision_context
            )
        else:
            reply = await ask_yuko(message_text, user_id, full_context)

    if not reply.get("text") and not reply.get("sticker"):
        return

    # send sticker first if applicable
    sticker_key = reply.get("sticker")
    if sticker_key and sticker_key in STICKERS and _can_send_sticker(message.chat.id):
        await message.answer_sticker(STICKERS[sticker_key])
        await asyncio.sleep(0.6)

    # send anime poster if LLM requested one
    anime_title = reply.get("anime_image")
    if anime_title and _should_send_anime_image(message_text, anime_context):
        anime = await search_anime(anime_title)
        if anime and anime.get("image_url"):
            await message.answer_photo(
                anime["image_url"],
                caption=f"<b>{anime['title']}</b> — ⭐ {anime['score']}",
            )

    # send text reply
    if reply.get("text"):
        sent = await message.reply(reply["text"])
        _bot_messages[sent.message_id] = reply["text"][:100]
        _last_reply[message.chat.id] = datetime.now()
