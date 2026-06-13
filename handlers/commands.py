from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message
from services.coffee import format_menu
from services.anime import get_currently_airing, format_airing
from config import OPT_OUT_USERS

router = Router()


@router.message(Command("start"))
async def cmd_start(message: Message):
    await message.reply(
        f"Heyyy 👋 I'm Hana — your anime-obsessed barista.\n"
        f"Ask me about the menu, anime news, or just chat!\n\n"
        f"Type /help to see what I can do.\n\n"
        f"Your Telegram ID: <code>{message.from_user.id}</code>"
    )


@router.message(Command("help"))
async def cmd_help(message: Message):
    await message.reply(
        "<b>What I can do:</b>\n\n"
        "💬 <b>Just chat</b> — mention me or reply to my message and I'll respond. "
        "I follow the conversation even when I'm quiet.\n\n"
        "☕ <b>Menu</b> — /menu shows everything with prices. "
        "Ask me what to order based on your mood or a favourite anime and I'll pick something.\n\n"
        "📺 <b>Anime news</b> — /news shows what's currently airing.\n\n"
        "🧠 <b>Memory</b> — I remember things you tell me: your name, favourite shows, usual drink. "
        "I won't announce it, just use it naturally.\n\n"
        "🙈 <b>Privacy</b> — /dontreadme and I'll stop reading your messages entirely. "
        "/readmeplease to come back.\n\n"
        "<i>I don't reply to everything — only when you talk to me or something relevant comes up.</i>\n\n"
        "See also: /privacy"
    )


@router.message(Command("menu"))
async def cmd_menu(message: Message):
    await message.answer(format_menu(), parse_mode="Markdown")


@router.message(Command("news"))
async def cmd_news(message: Message):
    shows = await get_currently_airing(5)
    await message.answer(format_airing(shows), parse_mode="Markdown")


@router.message(Command("dontreadme"))
async def cmd_optout(message: Message):
    OPT_OUT_USERS.add(message.from_user.id)
    await message.reply("Got it, I'll ignore your messages 🙈")


@router.message(Command("readmeplease"))
async def cmd_optin(message: Message):
    OPT_OUT_USERS.discard(message.from_user.id)
    await message.reply("Welcome back! I can see you again 👀")


@router.message(Command("privacy"))
async def cmd_privacy(message: Message):
    await message.reply(
        "<b>Privacy Policy</b>\n\n"
        "<b>What I collect</b>\n"
        "— Your first name and Telegram user ID, to personalise replies.\n"
        "— Messages you send in this group, to follow conversation context and respond relevantly.\n"
        "— Facts you share voluntarily (favourite anime, usual drink, etc.), stored to improve future replies.\n\n"
        "<b>What I do with it</b>\n"
        "— Your messages may be sent to OpenAI's API to generate responses. "
        "OpenAI's data policy applies: https://openai.com/policies/privacy-policy\n"
        "— Data is stored locally on the bot's server. It is not sold or shared with third parties.\n\n"
        "<b>Opt out</b>\n"
        "— Use /dontreadme at any time. Your messages will no longer be read, logged, or sent to any AI.\n"
        "— Use /readmeplease to opt back in.\n\n"
        "<b>Data retention</b>\n"
        "— Conversation history is kept to a rolling window of the last 20 messages per user.\n"
        "— To request deletion of your stored data, contact the group admin.\n\n"
        "<i>This bot is operated by the café team, not by Telegram.</i>"
    )
