from aiogram import Router, Bot
from aiogram.filters import Command
from aiogram.types import Message
from services.coffee import format_menu
from services.anime import get_currently_airing, format_airing
from config import OPT_OUT_USERS, STICKERS, FEEDBACK_CHAT_ID

router = Router()


@router.message(Command("start"))
async def cmd_start(message: Message):
    await message.reply(
        f"Привіт 👋 Я Хана — твоя баріста-аніме-фанатка.\n"
        f"Питай про меню, аніме-новини або просто спілкуйся!\n\n"
        f"Напиши /help щоб дізнатись, що я вмію.\n\n"
        f"Твій Telegram ID: <code>{message.from_user.id}</code>"
    )


@router.message(Command("help"))
async def cmd_help(message: Message):
    await message.reply(
        "<b>Що я вмію:</b>\n\n"
        "💬 <b>Просто спілкуватись</b> — згадай мене або відповідай на моє повідомлення, і я відреагую. "
        "Я стежу за розмовою навіть коли мовчу.\n\n"
        "☕ <b>Меню</b> — /menu покаже все з цінами. "
        "Запитай, що замовити за настроєм або улюбленим аніме — підберу щось.\n\n"
        "📺 <b>Аніме-новини</b> — /news покаже, що зараз виходить.\n\n"
        "🧠 <b>Пам'ять</b> — я запам'ятовую речі, які ти мені розповідаєш: ім'я, улюблені серіали, звичний напій. "
        "Не оголошую це — просто використовую природно.\n\n"
        "🙈 <b>Конфіденційність</b> — /dontreadme і я перестану читати твої повідомлення. "
        "/readmeplease щоб повернутись.\n\n"
        "💡 <b>Ідеї та відгуки</b> — /idea твій текст — надішлю команді кав'ярні.\n\n"
        "<i>Я відповідаю не на все — лише коли звертаються до мене або є щось по темі.</i>\n\n"
        "Дивись також: /privacy"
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
    await message.reply("Зрозуміла, ігноруватиму твої повідомлення 🙈")


@router.message(Command("readmeplease"))
async def cmd_optin(message: Message):
    OPT_OUT_USERS.discard(message.from_user.id)
    await message.reply("З поверненням! Тепер я знову тебе бачу 👀")


@router.message(Command("idea"))
async def cmd_idea(message: Message, bot: Bot):
    # extract text after /idea
    parts = message.text.split(None, 1)
    if len(parts) < 2 or not parts[1].strip():
        await message.reply(
            "Напиши свою ідею або відгук після команди:\n"
            "<code>/idea твій текст тут</code>"
        )
        return

    await bot.send_message(FEEDBACK_CHAT_ID, f"💡 Новий відгук від {message.from_user.first_name} (@{message.from_user.username}):")
    await bot.forward_message(FEEDBACK_CHAT_ID, message.chat.id, message.message_id)
    await message.answer_sticker(STICKERS["shy"])
    await message.reply(
        "Дякую, твоє повідомлення надіслано 💌\n"
        "Для мене дуже важлива кожна думка — я ставатиму краще 💕"
    )


@router.message(Command("privacy"))
async def cmd_privacy(message: Message):
    await message.reply(
        "<b>Політика конфіденційності</b>\n\n"
        "<b>Що я збираю</b>\n"
        "— Твоє ім'я та Telegram ID, щоб персоналізувати відповіді.\n"
        "— Повідомлення, які ти надсилаєш у цій групі, щоб стежити за контекстом розмови.\n"
        "— Факти, які ти повідомляєш добровільно (улюблене аніме, звичний напій тощо).\n\n"
        "<b>Що я з цим роблю</b>\n"
        "— Твої повідомлення можуть надсилатись до API OpenAI для генерації відповідей. "
        "Застосовується політика OpenAI: https://openai.com/policies/privacy-policy\n"
        "— Дані зберігаються локально на сервері бота. Не продаються і не передаються третім особам.\n\n"
        "<b>Відмова від участі</b>\n"
        "— Використовуй /dontreadme будь-коли. Твої повідомлення більше не читатимуться, не логуватимуться і не надсилатимуться до AI.\n"
        "— /readmeplease щоб повернутись.\n\n"
        "<b>Зберігання даних</b>\n"
        "— Історія розмов зберігається у ковзному вікні останніх 20 повідомлень на користувача.\n"
        "— Щоб запросити видалення своїх даних — звернись до адміністратора групи.\n\n"
        "<i>Цей бот керується командою кав'ярні, а не Telegram.</i>"
    )
