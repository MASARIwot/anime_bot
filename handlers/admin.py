from aiogram import Bot, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from config import ADMIN_IDS
from services.coffee import MENU, SECTION_LABELS, format_menu, save_menu
from services.moderation import TOXIC_KEYWORDS, add_to_blocklist, add_warn

router = Router()


def is_admin(message: Message) -> bool:
    return message.from_user.id in ADMIN_IDS


@router.message(Command("menu_add"))
async def menu_add(message: Message):
    if not is_admin(message):
        return
    try:
        _, rest = message.text.split(" ", 1)
        section, name, price, desc = [p.strip() for p in rest.split("|")]
        assert section in MENU
    except Exception:
        await message.reply(
            "Format: `/menu_add section | Name | price | desc`\n"
            "Sections: `coffee` `tea` `cold`",
            parse_mode="Markdown",
        )
        return
    MENU[section][name] = {"price": price, "desc": desc}
    save_menu(MENU)
    await message.reply(
        f"✅ Added *{name}* to {SECTION_LABELS[section]}", parse_mode="Markdown"
    )


@router.message(Command("menu_remove"))
async def menu_remove(message: Message):
    if not is_admin(message):
        return
    try:
        _, rest = message.text.split(" ", 1)
        section, name = [p.strip() for p in rest.split("|")]
        assert name in MENU.get(section, {})
    except Exception:
        await message.reply(
            "Format: `/menu_remove section | Name`", parse_mode="Markdown"
        )
        return
    del MENU[section][name]
    save_menu(MENU)
    await message.reply(f"🗑 Removed *{name}*", parse_mode="Markdown")


@router.message(Command("menu_price"))
async def menu_price(message: Message):
    if not is_admin(message):
        return
    try:
        _, rest = message.text.split(" ", 1)
        name, new_price = [p.strip() for p in rest.split("|")]
    except Exception:
        await message.reply(
            "Format: `/menu_price Name | new_price`", parse_mode="Markdown"
        )
        return
    for section in MENU.values():
        if name in section:
            section[name]["price"] = new_price
            save_menu(MENU)
            await message.reply(
                f"✅ *{name}* updated to {new_price} UAH", parse_mode="Markdown"
            )
            return
    await message.reply(f"❌ *{name}* not found in menu", parse_mode="Markdown")


@router.message(Command("menu_show_admin"))
async def menu_show_admin(message: Message):
    if not is_admin(message):
        return
    await message.reply(format_menu(), parse_mode="Markdown")


@router.callback_query(lambda c: c.data and c.data.startswith("rep_"))
async def handle_report_action(callback: CallbackQuery, bot: Bot):
    parts = callback.data.split("|")
    action = parts[0]
    original = callback.message.text or ""

    if action == "rep_warn":
        user_id_str = parts[1] if len(parts) > 1 else "0"
        user_name = parts[2] if len(parts) > 2 else "користувача"
        try:
            uid = int(user_id_str)
        except ValueError:
            uid = 0
        warn_count = add_warn(uid, user_name, "скарга від учасника групи")
        await callback.message.edit_text(
            original
            + f"\n\n✅ <b>Дія виконана:</b> попередження зафіксовано для {user_name} (всього попереджень: {warn_count})",
            parse_mode="HTML",
        )
    elif action == "rep_block":
        keyword = parts[1].strip() if len(parts) > 1 else ""
        if keyword and add_to_blocklist(keyword):
            await callback.message.edit_text(
                original
                + f"\n\n🚫 <b>Дія виконана:</b> «{keyword}» додано до блок-листа і збережено в blocklist.json",
                parse_mode="HTML",
            )
        else:
            await callback.answer(
                (
                    "Ключове слово вже є в блок-листі або не вказано"
                    if keyword
                    else "LLM не запропонував ключове слово"
                ),
                show_alert=True,
            )
            return
    elif action == "rep_dismiss":
        await callback.message.edit_text(
            original + "\n\n✅ <b>Дія виконана:</b> скаргу відхилено",
            parse_mode="HTML",
        )

    await callback.answer()
