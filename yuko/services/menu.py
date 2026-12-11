"""Café menu display, section browsing, and admin edits."""

from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone

from yuko.data.menu_static import EXTRAS, KNOWN_SECTIONS, MOOD_LABELS, MOOD_PICKS, SECTION_LABELS
from yuko.domain.menu import MenuItem
from yuko.domain.view import Button, CallbackOutcome, RichSection, Screen
from yuko.services.rich_docs import menu_document, plain
from yuko.i18n import catalog
from yuko.repositories.menu import MenuRepository
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.services.memory import callback_data
from yuko.settings import ConfigLoader

MENU_TTL = timedelta(days=7)
SECTION_ORDER = ("coffee", "tea", "cold")


def escape(value: str) -> str:
    return html.escape(value or "", quote=False)


def _parts(raw: str) -> list[str]:
    return [part.strip() for part in (raw or "").split("|")]


def _label(language: str, section: str) -> str:
    labels = SECTION_LABELS.get(language) or SECTION_LABELS["uk"]
    return labels.get(section, section)


class MenuService:
    def __init__(
        self,
        menu: MenuRepository,
        pending: PendingActionRepository,
        config: ConfigLoader | None = None,
    ) -> None:
        self._menu = menu
        self._pending = pending
        self._config = config

    def is_admin(self, user_id: int) -> bool:
        if self._config is None:
            return False
        return user_id in self._config.admin_ids

    async def _button(
        self,
        *,
        text: str,
        chat_id: int,
        thread_id: int,
        language: str,
        action: str,
        **payload: str,
    ) -> Button:
        stored = await self._pending.add(
            kind="menu_action",
            chat_id=chat_id,
            thread_id=thread_id,
            owner_user_id=None,
            expires_at=datetime.now(timezone.utc) + MENU_TTL,
            payload={"action": action, "language": language, **payload},
        )
        return Button(text=text[:40], callback_data=callback_data(stored.id, "open"))

    async def _nav_rows(self, language: str, chat_id: int, thread_id: int) -> tuple[tuple[Button, ...], ...]:
        rows: list[tuple[Button, ...]] = []
        section_buttons = []
        for section in SECTION_ORDER:
            section_buttons.append(
                await self._button(
                    text=_label(language, section),
                    chat_id=chat_id,
                    thread_id=thread_id,
                    language=language,
                    action="section",
                    section=section,
                )
            )
        rows.append(tuple(section_buttons))
        rows.append(
            (
                await self._button(
                    text=_label(language, "extras"),
                    chat_id=chat_id,
                    thread_id=thread_id,
                    language=language,
                    action="extras",
                ),
                await self._button(
                    text=_label(language, "moods"),
                    chat_id=chat_id,
                    thread_id=thread_id,
                    language=language,
                    action="moods",
                ),
            )
        )
        return tuple(rows)

    def _item_lines(self, items: list[MenuItem], language: str) -> list[str]:
        lines: list[str] = []
        for item in items:
            lines.append(
                f"<b>{escape(item.name)}</b> — {escape(item.price)} {escape(catalog(language).MENU_PRICE_CURRENCY)}"
            )
            if item.description:
                lines.append(escape(item.description))
        return lines

    async def board(self, language: str, chat_id: int, thread_id: int = 0) -> Screen:
        strings = catalog(language)
        items = await self._menu.list_all()
        if not items:
            return Screen(text=strings.MENU_EMPTY, html=True)
        grouped: dict[str, list[MenuItem]] = {}
        for item in items:
            grouped.setdefault(item.section, []).append(item)
        lines = [strings.MENU_TITLE, "", strings.MENU_PICK]
        order = [section for section in SECTION_ORDER if section in grouped]
        order.extend(sorted(section for section in grouped if section not in SECTION_ORDER))
        for section in order:
            lines.append(f"\n<b>{escape(_label(language, section))}</b>")
            lines.extend(self._item_lines(grouped[section], language))
        lines.append(f"\n<b>{escape(strings.MENU_EXTRAS_TITLE)}</b>")
        for name, price in EXTRAS.items():
            lines.append(f"{escape(name)} — {escape(price)}")
        currency = catalog(language).MENU_PRICE_CURRENCY
        sections = []
        for section in order:
            sections.append(
                RichSection(
                    heading=_label(language, section),
                    columns=(" ", currency),
                    rows=tuple(
                        (item.name, f"{item.price} {currency}", item.description or "")
                        for item in grouped[section]
                    ),
                )
            )
        sections.append(
            RichSection(
                heading=strings.MENU_EXTRAS_TITLE,
                columns=(" ", ""),
                rows=tuple((name, price) for name, price in EXTRAS.items()),
            )
        )
        return Screen(
            text="\n".join(lines),
            rows=await self._nav_rows(language, chat_id, thread_id),
            html=True,
            rich=menu_document(plain(strings.MENU_TITLE), strings.MENU_PICK, sections),
        )

    async def section_screen(
        self, section: str, language: str, chat_id: int, thread_id: int = 0
    ) -> Screen:
        strings = catalog(language)
        if section == "extras":
            lines = [f"<b>{escape(strings.MENU_EXTRAS_TITLE)}</b>"]
            for name, price in EXTRAS.items():
                lines.append(f"{escape(name)} — {escape(price)}")
        else:
            items = await self._menu.list_section(section)
            lines = [f"<b>{escape(_label(language, section))}</b>"]
            if not items:
                lines.append(strings.MENU_SECTION_EMPTY)
            else:
                lines.extend(self._item_lines(items, language))
        back = await self._button(
            text=strings.MENU_BACK,
            chat_id=chat_id,
            thread_id=thread_id,
            language=language,
            action="home",
        )
        if section == "extras":
            rich_rows = tuple((name, price) for name, price in EXTRAS.items())
            heading = strings.MENU_EXTRAS_TITLE
        else:
            currency = catalog(language).MENU_PRICE_CURRENCY
            rich_rows = tuple((item.name, f"{item.price} {currency}", item.description or "") for item in items)
            heading = _label(language, section)
        return Screen(
            text="\n".join(lines),
            rows=((back,),),
            html=True,
            rich=menu_document(heading, "", [RichSection(heading=heading, rows=rich_rows)]),
        )

    async def moods_screen(self, language: str, chat_id: int, thread_id: int = 0) -> Screen:
        labels = MOOD_LABELS.get(language) or MOOD_LABELS["uk"]
        buttons = []
        for mood in MOOD_PICKS:
            buttons.append(
                await self._button(
                    text=labels.get(mood, mood),
                    chat_id=chat_id,
                    thread_id=thread_id,
                    language=language,
                    action="mood",
                    mood=mood,
                )
            )
        rows = tuple(tuple(buttons[index : index + 2]) for index in range(0, len(buttons), 2))
        back = await self._button(
            text=catalog(language).MENU_BACK,
            chat_id=chat_id,
            thread_id=thread_id,
            language=language,
            action="home",
        )
        return Screen(
            text=f"<b>{escape(_label(language, 'moods'))}</b>\n{catalog(language).MENU_PICK}",
            rows=rows + ((back,),),
            html=True,
        )

    async def mood_screen(self, mood: str, language: str, chat_id: int, thread_id: int = 0) -> Screen:
        strings = catalog(language)
        pick = MOOD_PICKS.get(mood)
        if pick is None:
            text = strings.MENU_SECTION_EMPTY
        else:
            drink, note = pick
            text = strings.MENU_MOOD_LINE.format(drink=escape(drink), note=escape(note))
        back = await self._button(
            text=strings.MENU_BACK,
            chat_id=chat_id,
            thread_id=thread_id,
            language=language,
            action="home",
        )
        moods = await self._button(
            text=_label(language, "moods"),
            chat_id=chat_id,
            thread_id=thread_id,
            language=language,
            action="moods",
        )
        return Screen(text=text, rows=((moods, back),), html=True)

    async def open(self, payload: dict, chat_id: int, thread_id: int = 0) -> CallbackOutcome:
        language = str(payload.get("language") or "uk")
        if language not in {"uk", "en"}:
            language = "uk"
        action = str(payload.get("action") or "")
        if action == "home":
            return CallbackOutcome(edit=await self.board(language, chat_id, thread_id), changed=True)
        if action == "section":
            section = str(payload.get("section") or "")
            return CallbackOutcome(
                edit=await self.section_screen(section, language, chat_id, thread_id),
                changed=True,
            )
        if action == "extras":
            return CallbackOutcome(
                edit=await self.section_screen("extras", language, chat_id, thread_id),
                changed=True,
            )
        if action == "moods":
            return CallbackOutcome(edit=await self.moods_screen(language, chat_id, thread_id), changed=True)
        if action == "mood":
            return CallbackOutcome(
                edit=await self.mood_screen(str(payload.get("mood") or ""), language, chat_id, thread_id),
                changed=True,
            )
        return CallbackOutcome(toast=catalog(language).CALLBACK_EXPIRED, alert=True)

    async def admin_show(self, user_id: int, language: str) -> str | None:
        if not self.is_admin(user_id):
            return None
        screen = await self.board(language, chat_id=user_id)
        return screen.text

    async def admin_add(self, user_id: int, raw: str, language: str) -> str | None:
        if not self.is_admin(user_id):
            return None
        strings = catalog(language)
        parts = _parts(raw)
        if len(parts) != 4 or not all(parts):
            return strings.MENU_ADD_USAGE
        section, name, price, description = parts
        section = section.lower()
        if section not in KNOWN_SECTIONS:
            return strings.MENU_BAD_SECTION
        await self._menu.upsert(section=section, name=name, price=price, description=description)
        return strings.MENU_ADDED.format(name=escape(name), section=escape(section))

    async def admin_remove(self, user_id: int, raw: str, language: str) -> str | None:
        if not self.is_admin(user_id):
            return None
        strings = catalog(language)
        parts = _parts(raw)
        if len(parts) != 2 or not all(parts):
            return strings.MENU_REMOVE_USAGE
        section, name = parts
        section = section.lower()
        if section not in KNOWN_SECTIONS:
            return strings.MENU_BAD_SECTION
        removed = await self._menu.delete(section, name)
        if not removed:
            return strings.MENU_NOT_FOUND.format(name=escape(name))
        return strings.MENU_REMOVED.format(name=escape(name))

    async def admin_price(self, user_id: int, raw: str, language: str) -> str | None:
        if not self.is_admin(user_id):
            return None
        strings = catalog(language)
        parts = _parts(raw)
        if len(parts) == 3 and all(parts):
            section, name, price = parts
            section = section.lower()
            if section not in KNOWN_SECTIONS:
                return strings.MENU_BAD_SECTION
            updated = await self._menu.update_price(section, name, price)
            if updated is None:
                return strings.MENU_NOT_FOUND.format(name=escape(name))
            return strings.MENU_PRICE_UPDATED.format(name=escape(updated.name), price=escape(updated.price))
        if len(parts) == 2 and all(parts):
            name, price = parts
            matches = await self._menu.find_by_name(name)
            if not matches:
                return strings.MENU_NOT_FOUND.format(name=escape(name))
            if len(matches) > 1:
                return strings.MENU_AMBIGUOUS
            updated = await self._menu.update_price(matches[0].section, matches[0].name, price)
            if updated is None:
                return strings.MENU_NOT_FOUND.format(name=escape(name))
            return strings.MENU_PRICE_UPDATED.format(name=escape(updated.name), price=escape(updated.price))
        return strings.MENU_PRICE_USAGE
