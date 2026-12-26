"""Apply remember candidates, confirm sensitive facts, and list or delete them."""

from __future__ import annotations

import html
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from yuko.agents.deps import AgentDeps
from yuko.agents.sensitivity import SensitivityChecker
from yuko.domain.fact_display import FactDisplay
from yuko.domain.memory import Fact
from yuko.domain.turn import RememberCandidate
from yuko.domain.view import Button, ConfirmationPrompt, Screen
from yuko.i18n import catalog
from yuko.repositories.chats import ChatRepository
from yuko.repositories.facts import FactRepository
from yuko.repositories.pending_actions import PendingActionRepository

PAGE_SIZE = 5
ACTION_TTL = timedelta(days=1)
GROUP_CONFIRMATION_NOTICE_WINDOW = timedelta(days=1)
FACT_DISPLAY = FactDisplay()


def callback_data(action_id: str, verb: str) -> str:
    data = f"cb:{action_id}:{verb}"
    if len(data.encode("utf-8")) > 64:
        raise ValueError("callback data exceeds 64 bytes")
    return data


def escape(value: str) -> str:
    return html.escape(value or "", quote=False)


def screen_action_ids(screen: Screen) -> list[str]:
    ids: list[str] = []
    for row in screen.rows:
        for button in row:
            data = button.callback_data or ""
            if not data.startswith("cb:") or ":" not in data[3:]:
                continue
            token, _verb = data[3:].rsplit(":", 1)
            if token:
                ids.append(token)
    return ids


class MemoryService:
    def __init__(
        self,
        facts: FactRepository,
        pending: PendingActionRepository,
        sensitivity: SensitivityChecker | None = None,
        chats: ChatRepository | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._facts = facts
        self._pending = pending
        self._sensitivity = sensitivity
        self._chats = chats
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._group_confirmation_notices: dict[int, datetime] = {}

    async def apply(
        self,
        *,
        user_id: int,
        chat_id: int,
        thread_id: int,
        candidates: tuple[RememberCandidate, ...],
        deps: AgentDeps,
        language: str = "uk",
    ) -> list[ConfirmationPrompt]:
        """Save ordinary facts quietly. Sensitive, uncertain, and corrections wait for confirmation."""
        prompts: list[ConfirmationPrompt] = []
        for candidate in candidates:
            key = candidate.key.strip().lower()
            value = candidate.value.strip()
            if not key or not value:
                continue
            existing = await self._facts.get(user_id, chat_id, key)
            sensitivity = candidate.sensitivity
            if sensitivity not in {"ordinary", "sensitive", "uncertain"}:
                if self._sensitivity is not None:
                    try:
                        sensitivity = await self._sensitivity.classify(key=key, value=value, deps=deps)
                    except Exception:
                        sensitivity = "uncertain"
                else:
                    sensitivity = "uncertain"
            correction = existing is not None and existing.confirmed and existing.value != value
            if sensitivity == "ordinary" and not correction:
                await self._facts.upsert(
                    user_id=user_id,
                    origin_chat_id=chat_id,
                    key=key,
                    value=value,
                    sensitivity="ordinary",
                    confirmed=True,
                    scope="chat",
                )
                continue

            marked = "uncertain" if correction else sensitivity
            if marked not in {"sensitive", "uncertain"}:
                marked = "uncertain"
            if existing is None or not existing.confirmed:
                # An unconfirmed candidate does not replace a confirmed value.
                await self._facts.upsert(
                    user_id=user_id,
                    origin_chat_id=chat_id,
                    key=key,
                    value=value,
                    sensitivity=marked,
                    confirmed=False,
                    scope="chat",
                )
            prompts.append(
                await self._confirmation(
                    user_id=user_id,
                    chat_id=chat_id,
                    thread_id=thread_id,
                    key=key,
                    value=value,
                    sensitivity=marked,
                    language=language,
                )
            )
        return prompts

    async def _confirmation(
        self,
        *,
        user_id: int,
        chat_id: int,
        thread_id: int,
        key: str,
        value: str,
        sensitivity: str,
        language: str,
    ) -> ConfirmationPrompt:
        expires = datetime.now(timezone.utc) + ACTION_TTL
        payload = {
            "key": key,
            "value": value,
            "sensitivity": sensitivity,
            "origin_chat_id": chat_id,
            "language": language,
        }
        save = await self._pending.add(
            kind="confirm_fact",
            chat_id=chat_id,
            owner_user_id=user_id,
            thread_id=thread_id,
            expires_at=expires,
            payload={**payload, "decision": "save"},
        )
        skip = await self._pending.add(
            kind="confirm_fact",
            chat_id=chat_id,
            owner_user_id=user_id,
            thread_id=thread_id,
            expires_at=expires,
            payload={**payload, "decision": "skip", "pair": save.id},
        )
        return ConfirmationPrompt(
            key=key,
            value=value,
            language=language,
            origin_chat_id=chat_id,
            save_action_id=save.id,
            skip_action_id=skip.id,
            sensitivity=sensitivity,
        )

    def confirmation_screen(self, prompt: ConfirmationPrompt) -> Screen:
        strings = catalog(prompt.language)
        text = strings.MEMORY_CONFIRM.format(
            fact=escape(FACT_DISPLAY.line(prompt.key, prompt.value, prompt.language))
        )
        return Screen(
            text=text,
            rows=(
                (
                    Button(strings.MEMORY_SAVE, callback_data(prompt.save_action_id, "save"), style="success"),
                    Button(strings.MEMORY_SKIP, callback_data(prompt.skip_action_id, "skip")),
                ),
            ),
        )

    def group_confirmation_notice(self, language: str) -> Screen:
        strings = catalog(language)
        return Screen(
            text=strings.MEMORY_GROUP_NOTICE,
            deep_link_payload="memory",
            deep_link_label=strings.MEMORY_OPEN_DM,
        )

    def group_memory_notice(self, language: str) -> Screen:
        """Public group pointer for /memory. Never reuses the confirmation line."""
        strings = catalog(language)
        return Screen(
            text=strings.MEMORY_LIST_GROUP_NOTICE,
            deep_link_payload="memory",
            deep_link_label=strings.MEMORY_OPEN_DM,
        )

    def claim_group_confirmation_notice(self, user_id: int) -> bool:
        """Allow one public confirmation deep-link per person per day."""
        current = self._now()
        last = self._group_confirmation_notices.get(user_id)
        if last is not None and current - last < GROUP_CONFIRMATION_NOTICE_WINDOW:
            return False
        self._group_confirmation_notices[user_id] = current
        return True

    def release_group_confirmation_notice(self, user_id: int) -> None:
        """Undo a claim when the public notice never landed."""
        self._group_confirmation_notices.pop(user_id, None)

    async def prompt_binding(self, prompt: ConfirmationPrompt) -> tuple[int, int] | None:
        action = await self._pending.get(prompt.save_action_id)
        if action is None:
            return None
        return action.chat_id, action.thread_id

    async def screen_binding(self, screen: Screen) -> tuple[int, int] | None:
        ids = screen_action_ids(screen)
        if not ids:
            return None
        action = await self._pending.get(ids[0])
        if action is None:
            return None
        return action.chat_id, action.thread_id

    async def relocate_prompt(
        self, prompt: ConfirmationPrompt, chat_id: int, thread_id: int = 0
    ) -> None:
        await self._pending.relocate(
            [prompt.save_action_id, prompt.skip_action_id], chat_id, thread_id
        )

    async def relocate_screen(self, screen: Screen, chat_id: int, thread_id: int = 0) -> None:
        ids = screen_action_ids(screen)
        if ids:
            await self._pending.relocate(ids, chat_id, thread_id)

    async def bind_prompt(self, prompt: ConfirmationPrompt, message_id: int) -> None:
        await self._pending.set_prompt_message_id(prompt.save_action_id, message_id)
        await self._pending.set_prompt_message_id(prompt.skip_action_id, message_id)

    async def memory_screen(
        self,
        *,
        user_id: int,
        chat_id: int,
        language: str,
        page: int = 0,
        grouped: bool = False,
    ) -> Screen:
        strings = catalog(language)
        if grouped:
            facts = [fact for fact in await self._facts.list_for_user(user_id) if fact.confirmed]
            facts.sort(key=lambda fact: (fact.origin_chat_id, fact.key))
        else:
            facts = await self._facts.list_for_chat(user_id, chat_id, confirmed_only=True)
            facts = [fact for fact in facts if fact.origin_chat_id == chat_id and fact.confirmed]
        if not facts:
            title = strings.SETTINGS_FACTS_TITLE if grouped else strings.MEMORY_TITLE
            empty = strings.MEMORY_EMPTY
            # Chat-scoped /memory looks "broken" after teaching in another chat (e.g. café → DM).
            if not grouped:
                others = [
                    fact
                    for fact in await self._facts.list_for_user(user_id)
                    if fact.confirmed and fact.origin_chat_id != chat_id
                ]
                if others:
                    empty = strings.MEMORY_EMPTY_OTHER_CHATS
            return Screen(text=f"<b>{title}</b>\n\n{empty}")

        pages = max(1, (len(facts) + PAGE_SIZE - 1) // PAGE_SIZE)
        page = max(0, min(page, pages - 1))
        chunk = facts[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]
        title = strings.SETTINGS_FACTS_TITLE if grouped else strings.MEMORY_TITLE
        lines = [f"<b>{title}</b>", ""]
        rows: list[tuple[Button, ...]] = []
        current_chat: int | None = None
        for index, fact in enumerate(chunk, start=1):
            if grouped and fact.origin_chat_id != current_chat:
                current_chat = fact.origin_chat_id
                lines.append(f"<b>{escape(await self._chat_label(fact.origin_chat_id, language))}</b>")
            lines.append(escape(FACT_DISPLAY.line(fact.key, fact.value, language)))
            action = await self._pending.add(
                kind="forget_fact",
                chat_id=chat_id,
                owner_user_id=user_id,
                expires_at=datetime.now(timezone.utc) + ACTION_TTL,
                payload={
                    "fact_id": fact.id,
                    "page": page,
                    "chat_id": chat_id,
                    "grouped": grouped,
                    "language": language,
                },
            )
            rows.append((Button(f"{strings.MEMORY_DELETE} {index}", callback_data(action.id, "del"), style="danger"),))
        nav: list[Button] = []
        if page > 0:
            nav.append(await self._page_button(user_id, chat_id, language, page - 1, grouped, strings.MEMORY_PREV))
        if page < pages - 1:
            nav.append(await self._page_button(user_id, chat_id, language, page + 1, grouped, strings.MEMORY_NEXT))
        if nav:
            rows.append(tuple(nav))
        if pages > 1:
            lines.append("")
            lines.append(strings.MEMORY_PAGE.format(page=page + 1, pages=pages))
        return Screen(text="\n".join(lines), rows=tuple(rows))

    async def _page_button(
        self,
        user_id: int,
        chat_id: int,
        language: str,
        page: int,
        grouped: bool,
        label: str,
    ) -> Button:
        action = await self._pending.add(
            kind="memory_page",
            chat_id=chat_id,
            owner_user_id=user_id,
            expires_at=datetime.now(timezone.utc) + ACTION_TTL,
            payload={"page": page, "chat_id": chat_id, "grouped": grouped, "language": language},
        )
        return Button(label, callback_data(action.id, "page"))

    async def _chat_label(self, chat_id: int, language: str) -> str:
        if self._chats is not None:
            chat = await self._chats.get(chat_id)
            if chat is not None and chat.title:
                return chat.title
            if chat is not None and chat.chat_type == "private":
                return catalog(language).MEMORY_PRIVATE_CHAT
        return catalog(language).MEMORY_CHAT.format(chat_id=chat_id)

    async def pending_confirmation_screens(self, user_id: int, language: str) -> list[Screen]:
        screens: list[Screen] = []
        seen: set[tuple[str, str, int]] = set()
        for action in await self._pending.list_open_for_owner(user_id, "confirm_fact"):
            if action.payload.get("decision") != "save":
                continue
            key = str(action.payload.get("key") or "")
            value = str(action.payload.get("value") or "")
            origin = int(action.payload.get("origin_chat_id") or action.chat_id)
            marker = (key, value, origin)
            if marker in seen:
                continue
            seen.add(marker)
            skip_id = None
            for other in await self._pending.list_open_for_owner(user_id, "confirm_fact"):
                if other.payload.get("decision") == "skip" and other.payload.get("pair") == action.id:
                    skip_id = other.id
                    break
            if skip_id is None:
                continue
            screens.append(
                self.confirmation_screen(
                    ConfirmationPrompt(
                        key=key,
                        value=value,
                        language=str(action.payload.get("language") or language),
                        origin_chat_id=origin,
                        save_action_id=action.id,
                        skip_action_id=skip_id,
                        sensitivity=str(action.payload.get("sensitivity") or "uncertain"),
                    )
                )
            )
        return screens

    async def save_confirmation(self, action_payload: dict, user_id: int, language: str) -> Screen:
        key = str(action_payload.get("key") or "")
        value = str(action_payload.get("value") or "")
        origin = int(action_payload.get("origin_chat_id"))
        sensitivity = str(action_payload.get("sensitivity") or "uncertain")
        if sensitivity not in {"ordinary", "sensitive", "uncertain"}:
            sensitivity = "uncertain"
        saved = await self._facts.upsert(
            user_id=user_id,
            origin_chat_id=origin,
            key=key,
            value=value,
            sensitivity=sensitivity,
            confirmed=True,
            scope="chat",
        )
        forget = await self._pending.add(
            kind="forget_fact",
            chat_id=origin,
            owner_user_id=user_id,
            expires_at=datetime.now(timezone.utc) + ACTION_TTL,
            payload={"fact_id": saved.id, "page": 0, "chat_id": origin, "grouped": False, "language": language, "after_save": True},
        )
        strings = catalog(language)
        return Screen(
            text=strings.MEMORY_SAVED.format(fact=escape(FACT_DISPLAY.line(key, value, language))),
            rows=((Button(strings.MEMORY_FORGET, callback_data(forget.id, "forget"), style="danger"),),),
        )

    async def skip_confirmation(self, action_payload: dict, user_id: int, language: str) -> Screen:
        key = str(action_payload.get("key") or "")
        origin = int(action_payload.get("origin_chat_id"))
        await self._facts.delete_unconfirmed(user_id, origin, key)
        pair = action_payload.get("pair")
        if pair:
            await self._pending.consume(str(pair))
        return Screen(text=catalog(language).MEMORY_SKIPPED)

    async def forget_fact(self, action_payload: dict, user_id: int, language: str) -> Screen:
        fact_id = int(action_payload.get("fact_id"))
        fact: Fact | None = await self._facts.get_by_id(fact_id, user_id)
        if fact is None or fact.user_id != user_id:
            return Screen(text=catalog(language).MEMORY_MISSING)
        await self._facts.delete(fact_id, user_id)
        if action_payload.get("after_save"):
            return Screen(text=catalog(language).MEMORY_FORGOTTEN)
        return await self.memory_screen(
            user_id=user_id,
            chat_id=int(action_payload.get("chat_id") or fact.origin_chat_id),
            language=language,
            page=int(action_payload.get("page") or 0),
            grouped=bool(action_payload.get("grouped")),
        )
