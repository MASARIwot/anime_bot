"""Inline keyboards built from service screens."""

from __future__ import annotations

from aiogram.types import ForceReply, InlineKeyboardButton, InlineKeyboardMarkup

from yuko.domain.view import Screen


def deep_link(username: str, payload: str) -> str:
    return f"https://t.me/{username}?start={payload}"


def force_reply_for(screen: Screen) -> ForceReply:
    placeholder = (screen.force_reply_placeholder or "")[:64] or None
    return ForceReply(force_reply=True, selective=True, input_field_placeholder=placeholder)


def markup_for(screen: Screen, *, bot_username: str = "") -> InlineKeyboardMarkup | None:
    rows: list[list[InlineKeyboardButton]] = []
    for row in screen.rows:
        line: list[InlineKeyboardButton] = []
        for button in row:
            if button.url:
                line.append(InlineKeyboardButton(text=button.text, url=button.url))
            elif button.callback_data:
                kwargs: dict = {"text": button.text, "callback_data": button.callback_data}
                if button.style:
                    kwargs["style"] = button.style
                line.append(InlineKeyboardButton(**kwargs))
        if line:
            rows.append(line)
    if screen.deep_link_payload and bot_username:
        rows.append(
            [
                InlineKeyboardButton(
                    text=screen.deep_link_label or "Open",
                    url=deep_link(bot_username, screen.deep_link_payload),
                )
            ]
        )
    if not rows:
        if screen.force_reply:
            return InlineKeyboardMarkup(inline_keyboard=[], force_reply=True)
        return None
    if screen.force_reply:
        return InlineKeyboardMarkup(inline_keyboard=rows, force_reply=True)
    return InlineKeyboardMarkup(inline_keyboard=rows)
