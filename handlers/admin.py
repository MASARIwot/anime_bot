from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message
from services.coffee import MENU, save_menu, format_menu, SECTION_LABELS
from config import ADMIN_IDS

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
            parse_mode="Markdown"
        )
        return
    MENU[section][name] = {"price": price, "desc": desc}
    save_menu(MENU)
    await message.reply(f"✅ Added *{name}* to {SECTION_LABELS[section]}", parse_mode="Markdown")


@router.message(Command("menu_remove"))
async def menu_remove(message: Message):
    if not is_admin(message):
        return
    try:
        _, rest = message.text.split(" ", 1)
        section, name = [p.strip() for p in rest.split("|")]
        assert name in MENU.get(section, {})
    except Exception:
        await message.reply("Format: `/menu_remove section | Name`", parse_mode="Markdown")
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
        await message.reply("Format: `/menu_price Name | new_price`", parse_mode="Markdown")
        return
    for section in MENU.values():
        if name in section:
            section[name]["price"] = new_price
            save_menu(MENU)
            await message.reply(f"✅ *{name}* updated to {new_price} UAH", parse_mode="Markdown")
            return
    await message.reply(f"❌ *{name}* not found in menu", parse_mode="Markdown")


@router.message(Command("menu_show_admin"))
async def menu_show_admin(message: Message):
    if not is_admin(message):
        return
    await message.reply(format_menu(), parse_mode="Markdown")
