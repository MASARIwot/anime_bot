from aiogram import Bot, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from config import AppConfig, current_config
from services.coffee import (
    SECTION_LABELS,
    add_menu_item,
    format_menu,
    remove_menu_item,
    update_menu_price,
)
from services.moderation import add_to_blocklist, add_warn

router = Router()


def is_admin(message: Message, app_config: AppConfig | None = None) -> bool:
    config = app_config or current_config()
    return message.from_user.id in config.admin_ids


@router.message(Command("menu_add"))
async def menu_add(message: Message, app_config: AppConfig):
    if not is_admin(message, app_config):
        return
    try:
        _, rest = message.text.split(" ", 1)
        section, name, price, desc = [p.strip() for p in rest.split("|")]
        assert section in SECTION_LABELS
    except Exception:
        await message.reply(
            "Format: `/menu_add section | Name | price | desc`\n"
            "Sections: `coffee` `tea` `cold`",
            parse_mode="Markdown",
        )
        return
    await add_menu_item(section, name, price, desc)
    await message.reply(
        f"✅ Added *{name}* to {SECTION_LABELS[section]}", parse_mode="Markdown"
    )


@router.message(Command("menu_remove"))
async def menu_remove(message: Message, app_config: AppConfig):
    if not is_admin(message, app_config):
        return
    try:
        _, rest = message.text.split(" ", 1)
        section, name = [p.strip() for p in rest.split("|")]
    except Exception:
        await message.reply(
            "Format: `/menu_remove section | Name`", parse_mode="Markdown"
        )
        return
    if not await remove_menu_item(section, name):
        await message.reply(f"❌ *{name}* not found", parse_mode="Markdown")
        return
    await message.reply(f"🗑 Removed *{name}*", parse_mode="Markdown")


@router.message(Command("menu_price"))
async def menu_price(message: Message, app_config: AppConfig):
    if not is_admin(message, app_config):
        return
    try:
        _, rest = message.text.split(" ", 1)
        name, new_price = [p.strip() for p in rest.split("|")]
    except Exception:
        await message.reply(
            "Format: `/menu_price Name | new_price`", parse_mode="Markdown"
        )
        return
    if await update_menu_price(name, new_price):
        await message.reply(
            f"✅ *{name}* updated to {new_price} UAH", parse_mode="Markdown"
        )
    else:
        await message.reply(f"❌ *{name}* not found in menu", parse_mode="Markdown")


@router.message(Command("menu_show_admin"))
async def menu_show_admin(message: Message, app_config: AppConfig):
    if not is_admin(message, app_config):
        return
    await message.reply(await format_menu(), parse_mode="Markdown")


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
        warn_count = await add_warn(uid, user_name, "скарга від учасника групи")
        await callback.message.edit_text(
            original
            + f"\n\n✅ <b>Дія виконана:</b> попередження зафіксовано для {user_name} (всього попереджень: {warn_count})",
            parse_mode="HTML",
        )
    elif action == "rep_block":
        keyword = parts[1].strip() if len(parts) > 1 else ""
        if keyword and await add_to_blocklist(keyword):
            await callback.message.edit_text(
                original
                + f"\n\n🚫 <b>Дія виконана:</b> «{keyword}» додано до блок-листа",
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
