"""Authorize and apply opaque callback actions."""

from __future__ import annotations

from datetime import datetime, timezone

from yuko.domain.view import CallbackOutcome
from yuko.i18n import catalog
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.repositories.users import UserRepository
from yuko.services.language import choose_language
from yuko.services.memory import MemoryService
from yuko.services.privacy import PrivacyService


def parse_callback(data: str | None) -> tuple[str, str] | None:
    if not data or not data.startswith("cb:"):
        return None
    rest = data[3:]
    if ":" not in rest:
        return None
    token, verb = rest.rsplit(":", 1)
    if not token or not verb:
        return None
    return token, verb


class CallbackService:
    def __init__(
        self,
        pending: PendingActionRepository,
        memory: MemoryService,
        privacy: PrivacyService,
        users: UserRepository,
    ) -> None:
        self._pending = pending
        self._memory = memory
        self._privacy = privacy
        self._users = users

    async def _language(self, user_id: int, payload_language: str | None) -> str:
        if payload_language in {"uk", "en"}:
            user = await self._users.get(user_id)
            if user and user.preferred_language in {"uk", "en"} and payload_language:
                return payload_language
            return payload_language
        user = await self._users.get(user_id)
        return choose_language("", preferred=user.preferred_language if user else None, language_code=None)

    async def handle(self, data: str | None, actor_id: int) -> CallbackOutcome:
        parsed = parse_callback(data)
        if parsed is None:
            return CallbackOutcome()
        token, verb = parsed
        action = await self._pending.get(token)
        language = "uk"
        if action is not None:
            language = await self._language(actor_id, str(action.payload.get("language") or "") or None)
        strings = catalog(language)
        if action is None:
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        if action.owner_user_id is not None and action.owner_user_id != actor_id:
            return CallbackOutcome(toast=strings.CALLBACK_NOT_YOURS, alert=True)
        if action.consumed_at is not None or action.expires_at <= datetime.now(timezone.utc):
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)

        consumed = await self._pending.consume_if_owner(token, actor_id)
        if consumed is None:
            current = await self._pending.get(token)
            if current is not None and current.owner_user_id not in {None, actor_id}:
                return CallbackOutcome(toast=strings.CALLBACK_NOT_YOURS, alert=True)
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)

        payload = consumed.payload
        if consumed.kind == "confirm_fact" and verb == "save":
            screen = await self._memory.save_confirmation(payload, actor_id, language)
            return CallbackOutcome(edit=screen, changed=True, toast=strings.MEMORY_SAVE)
        if consumed.kind == "confirm_fact" and verb == "skip":
            screen = await self._memory.skip_confirmation(payload, actor_id, language)
            return CallbackOutcome(edit=screen, changed=True, toast=strings.MEMORY_SKIP)
        if consumed.kind == "forget_fact" and verb in {"forget", "del"}:
            screen = await self._memory.forget_fact(payload, actor_id, language)
            return CallbackOutcome(edit=screen, changed=True)
        if consumed.kind == "memory_page" and verb == "page":
            screen = await self._memory.memory_screen(
                user_id=actor_id,
                chat_id=int(payload.get("chat_id") or consumed.chat_id),
                language=language,
                page=int(payload.get("page") or 0),
                grouped=bool(payload.get("grouped")),
            )
            return CallbackOutcome(edit=screen, changed=True)
        if consumed.kind == "settings_action":
            return await self._settings(payload, actor_id, language, verb)
        return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)

    async def _settings(self, payload: dict, actor_id: int, language: str, verb: str) -> CallbackOutcome:
        action = str(payload.get("action") or "")
        chat_id = int(payload.get("chat_id") or actor_id)
        strings = catalog(language)
        if action == "toggle_opt":
            current = await self._privacy.is_opted_out(actor_id)
            await self._privacy.set_opt_out(actor_id, not current)
            screen = await self._privacy.settings_screen(actor_id, language, chat_id)
            return CallbackOutcome(edit=screen, changed=True)
        if action == "language" and verb in {"uk", "en"}:
            await self._users.set_preferred_language(actor_id, verb)
            screen = await self._privacy.settings_screen(actor_id, verb, chat_id)
            return CallbackOutcome(edit=screen, changed=True, toast=catalog(verb).LANGUAGE_SET.format(language=verb))
        if action == "delete_ask":
            screen = await self._privacy.delete_ask_screen(actor_id, language, chat_id)
            return CallbackOutcome(edit=screen, changed=True)
        if action == "delete_cancel":
            screen = await self._privacy.settings_screen(actor_id, language, chat_id)
            return CallbackOutcome(edit=screen, changed=True)
        if action == "delete_confirm":
            result = await self._privacy.delete_my_data(actor_id)
            return CallbackOutcome(
                edit=__import__("yuko.domain.view", fromlist=["Screen"]).Screen(text=strings.SETTINGS_DELETED),
                changed=True,
                copies_to_delete=result.copies,
                toast=strings.SETTINGS_DELETED,
            )
        return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
