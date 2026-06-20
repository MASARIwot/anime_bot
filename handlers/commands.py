from aiogram import Bot, Router
from aiogram.filters import Command
from aiogram.types import Message

from config import FEEDBACK_CHAT_ID, MODERATION_CHAT_ID, OPT_OUT_USERS, STICKERS
from services.anime import format_airing, get_currently_airing
from services.coffee import format_menu
from services.moderation import analyze_report
from services.web_search import search_web

router = Router()


@router.message(Command("start"))
async def cmd_start(message: Message):
    await message.reply(
        f"Привіт 👋 Я Юко — твоя баріста-аніме-фанатка.\n"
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
        "🌐 <b>Пошук в інтернеті</b> — /search запит знайде свіжу інформацію з вебу.\n\n"
        "🧠 <b>Пам'ять</b> — я запам'ятовую речі, які ти мені розповідаєш: ім'я, улюблені серіали, звичний напій. "
        "Не оголошую це — просто використовую природно.\n\n"
        "🙈 <b>Конфіденційність</b> — /dontreadme і я перестану читати твої повідомлення. "
        "/readmeplease щоб повернутись.\n\n"
        "💡 <b>Ідеї та відгуки</b> — /idea твій текст — надішлю команді кав'ярні.\n\n"
        "🚨 <b>Скарга</b> — відповідай на повідомлення командою /report причина.\n\n"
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


@router.message(Command("search"))
async def cmd_search(message: Message):
    parts = (message.text or "").split(None, 1)
    if len(parts) < 2 or not parts[1].strip():
        await message.reply(
            "Напиши пошуковий запит після команди:\n"
            "<code>/search що нового в аніме цього тижня</code>"
        )
        return

    query = parts[1].strip()
    results = await search_web(query, limit=5)
    if not results:
        await message.reply(
            "Нічого чіткого не знайшла 😿 Спробуй переформулювати запит."
        )
        return

    lines = [f"<b>🔎 Результати для:</b> {query}"]
    for i, item in enumerate(results, start=1):
        lines.append(
            f"\n<b>{i}. {item['title']}</b>\n" f"{item['snippet']}\n" f"{item['url']}"
        )

    await message.reply("\n".join(lines), disable_web_page_preview=True)


@router.message(Command("dontreadme"))
async def cmd_optout(message: Message):
    OPT_OUT_USERS.add(message.from_user.id)
    await message.reply("Зрозуміла, ігноруватиму твої повідомлення 🙈")  # Юко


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

    await bot.send_message(
        FEEDBACK_CHAT_ID,
        f"💡 Новий відгук від {message.from_user.first_name} (@{message.from_user.username}):",
    )
    await bot.forward_message(FEEDBACK_CHAT_ID, message.chat.id, message.message_id)
    await message.answer_sticker(STICKERS["shy"])
    await message.reply(
        "Дякую, твоє повідомлення надіслано 💌\n"
        "Для мене дуже важлива кожна думка — я ставатиму краще 💕"
    )


@router.message(Command("report"))
async def cmd_report(message: Message, bot: Bot):
    if not message.reply_to_message:
        await message.reply(
            "Відповідай командою /report на повідомлення яке хочеш заскаржити.\n"
            "Можна додати причину: <code>/report причина</code>"
        )
        return

    parts = message.text.split(None, 1)
    reason = parts[1].strip() if len(parts) > 1 else ""
    reported = message.reply_to_message
    reported_text = reported.text or reported.caption or "[не текстове повідомлення]"
    reported_user = reported.from_user.first_name or "невідомий"
    reported_user_id = reported.from_user.id

    await message.reply("Отримала, розбираюся 🔍")

    analysis = await analyze_report(reported_text, reason)

    severity_emoji = {"high": "🔴", "medium": "🟡", "low": "🟢"}.get(
        analysis["severity"], "⚪"
    )
    action_labels = {
        "warn": "⚠️ Попередити",
        "add_to_blocklist": "🚫 Блок-лист",
        "dismiss": "✅ Відхилити",
    }

    report_text = (
        f"<b>📋 Нова скарга</b>\n\n"
        f"<b>Репортував:</b> {message.from_user.first_name} (@{message.from_user.username})\n"
        f"<b>На кого:</b> {reported_user} (id: <code>{reported_user_id}</code>)\n"
        f"<b>Причина:</b> {reason or 'не вказано'}\n\n"
        f"<b>Повідомлення:</b>\n<i>{reported_text[:300]}</i>\n\n"
        f"{severity_emoji} <b>Вердикт:</b> {analysis['verdict']} ({analysis['severity']})\n"
        f"📝 {analysis['summary']}\n"
        f"💡 <b>Рекомендація:</b> {action_labels.get(analysis['suggested_action'], '—')}"
    )

    keyword = (analysis.get("blocklist_keyword") or "")[:30]
    reporter_id = message.from_user.id

    keyboard = {
        "inline_keyboard": [
            [
                {
                    "text": "⚠️ Попередити",
                    "callback_data": f"rep_warn|{reported_user_id}|{reported_user[:20]}",
                },
                {"text": "🚫 Блок-лист", "callback_data": f"rep_block|{keyword}"},
            ],
            [
                {"text": "✅ Відхилити", "callback_data": f"rep_dismiss|{reporter_id}"},
            ],
        ]
    }

    await bot.send_message(
        MODERATION_CHAT_ID, report_text, parse_mode="HTML", reply_markup=keyboard
    )
    await bot.forward_message(MODERATION_CHAT_ID, message.chat.id, reported.message_id)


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
