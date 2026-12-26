"""Authorize and apply opaque callback actions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from yuko.domain.tarot import TAROT_ANALYSIS_VERB, TAROT_SPREAD_KIND
from yuko.domain.turn import REPLY_RETRY_KIND, REPLY_RETRY_VERB, turn_request_from_payload
from yuko.domain.view import CallbackOutcome
from yuko.i18n import catalog
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.repositories.users import UserRepository
from yuko.services.language import choose_language, screen_callback_language
from yuko.services.memory import MemoryService
from yuko.services.menu import MenuService
from yuko.services.catalog_browse import CatalogBrowseService
from yuko.services.catalog_browse_busy import (
    CatalogBrowseBusyHold,
    CatalogBrowseBusyKey,
    CatalogBrowseBusyLock,
    CatalogBrowseBusyTicket,
)
from yuko.services.picker import AnimePickerService
from yuko.services.privacy import PrivacyService
from yuko.services.steam_news import SteamNewsPickerService
from yuko.services.tarot_analysis import TarotAnalysisService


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


@dataclass(frozen=True, slots=True)
class CatalogBusyRejected:
    """Second tap while a catalog callback is already in flight."""

    toast: str


class CallbackService:
    def __init__(
        self,
        pending: PendingActionRepository,
        memory: MemoryService,
        privacy: PrivacyService,
        users: UserRepository,
        menu: MenuService | None = None,
        picker: AnimePickerService | None = None,
        steam_news: SteamNewsPickerService | None = None,
        catalog_browse: CatalogBrowseService | None = None,
        catalog_busy: CatalogBrowseBusyLock | None = None,
        watch: object | None = None,
        polls: object | None = None,
        tarot_spread: object | None = None,
        tarot_analysis: TarotAnalysisService | None = None,
        turns: object | None = None,
        work: object | None = None,
    ) -> None:
        self._pending = pending
        self._memory = memory
        self._privacy = privacy
        self._users = users
        self._menu = menu
        self._picker = picker
        self._steam_news = steam_news
        self._catalog_browse = catalog_browse
        self._catalog_busy = catalog_busy
        self._watch = watch
        self._polls = polls
        self._tarot_spread = tarot_spread
        self._tarot_analysis = tarot_analysis
        self._turns = turns
        self._work = work

    def note_callback_arrival(
        self,
        *,
        chat_id: int | None,
        thread_id: int = 0,
        message_id: int | None = None,
    ) -> CatalogBrowseBusyTicket | None:
        """Snapshot the catalog busy epoch before the handler awaits."""
        if self._catalog_busy is None or chat_id is None:
            return None
        return self._catalog_busy.arrive(
            CatalogBrowseBusyKey(
                chat_id=chat_id,
                thread_id=thread_id,
                message_id=message_id,
            )
        )

    async def begin_catalog_callback(
        self,
        data: str | None,
        *,
        chat_id: int | None,
        thread_id: int = 0,
        message_id: int | None = None,
        language_code: str | None = None,
        actor_id: int = 0,
        arrival: CatalogBrowseBusyTicket | None = None,
    ) -> CatalogBrowseBusyHold | CatalogBusyRejected | None:
        """Gate catalog Далі/Меню/pick taps before handle + Telegram delivery.

        Returns:
            ``None`` when the callback is not catalog browse (no gate).
            ``CatalogBusyRejected`` when another catalog tap is in flight,
            or this tap arrived while one was in flight.
            ``CatalogBrowseBusyHold`` when acquired — release after delivery.
        """
        if self._catalog_busy is None or chat_id is None:
            return None
        parsed = parse_callback(data)
        if parsed is None:
            return None
        token, verb = parsed
        if verb != "open":
            return None
        if arrival is None:
            arrival = self.note_callback_arrival(
                chat_id=chat_id,
                thread_id=thread_id,
                message_id=message_id,
            )
        action = await self._pending.get(token)
        if action is None or action.kind != "catalog_browse":
            return None
        language = await self._language(
            actor_id,
            str(action.payload.get("language") or "") or None,
            language_code,
            prefer_payload=True,
        )
        key = CatalogBrowseBusyKey(
            chat_id=chat_id,
            thread_id=thread_id,
            message_id=message_id,
        )
        hold = self._catalog_busy.hold(key, arrival)
        if hold is None:
            return CatalogBusyRejected(toast=catalog(language).CATALOG_BROWSE_WAIT)
        return hold

    async def _language(
        self,
        user_id: int,
        payload_language: str | None,
        language_code: str | None = None,
        *,
        prefer_payload: bool = False,
    ) -> str:
        user = await self._users.get(user_id)
        preferred = user.preferred_language if user else None
        if prefer_payload and payload_language in {"uk", "en"}:
            return payload_language
        if preferred in {"uk", "en"}:
            return preferred
        if payload_language in {"uk", "en"} and not language_code:
            return payload_language
        return choose_language("", preferred=preferred, language_code=language_code)

    async def _screen_language(self, user_id: int, payload_language: str | None) -> str:
        """Keep a personal screen's language across taps unless /language was saved.

        Telegram ``language_code`` is not a saved choice: most Ukrainian members
        run an English client. Default to Ukrainian when the screen stored none.
        """
        user = await self._users.get(user_id)
        preferred = user.preferred_language if user else None
        return screen_callback_language(preferred=preferred, payload_language=payload_language)

    async def handle(
        self,
        data: str | None,
        actor_id: int,
        *,
        language_code: str | None = None,
        chat_id: int | None = None,
        thread_id: int = 0,
        message_id: int | None = None,
        reload_media=None,
    ) -> CallbackOutcome:
        parsed = parse_callback(data)
        if parsed is None:
            return CallbackOutcome()
        token, verb = parsed
        action = await self._pending.get(token)
        language = "uk"
        if action is not None:
            payload_language = str(action.payload.get("language") or "") or None
            if action.kind in {"confirm_fact", "forget_fact", "memory_page", "settings_action"}:
                language = await self._screen_language(actor_id, payload_language)
            else:
                language = await self._language(
                    actor_id,
                    payload_language,
                    language_code,
                    prefer_payload=action.kind
                    in {
                        "menu_action",
                        "pick",
                        "news_action",
                        "steam_pick",
                        "steam_news_action",
                        "catalog_browse",
                        "tarot_spread",
                        "poll_send",
                        "poll_fix",
                        "poll_cancel",
                        "watch_candidate",
                        "watch_schedule",
                        "watch_confirm",
                        "task_pause",
                        "task_resume",
                        "task_cancel",
                        "todo_take",
                        "todo_done",
                        REPLY_RETRY_KIND,
                    },
                )
        strings = catalog(language)
        if action is None:
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        if action.owner_user_id is not None and action.owner_user_id != actor_id:
            return CallbackOutcome(toast=strings.CALLBACK_NOT_YOURS, alert=True)
        if action.consumed_at is not None or action.expires_at <= datetime.now(timezone.utc):
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        if chat_id is not None and action.chat_id != chat_id:
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)

        if action.owner_user_id is None:
            return await self._public(
                action, verb, actor_id, language, chat_id, thread_id, message_id
            )

        consumed = await self._pending.consume_if_owner(token, actor_id)
        if consumed is None:
            current = await self._pending.get(token)
            if current is not None and current.owner_user_id not in {None, actor_id}:
                return CallbackOutcome(toast=strings.CALLBACK_NOT_YOURS, alert=True)
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)

        payload = consumed.payload
        if consumed.kind in {"poll_send", "poll_fix", "poll_cancel"} and self._polls is not None:
            return await self._polls.handle_callback(
                kind=consumed.kind,
                verb=verb,
                payload=payload,
                actor_id=actor_id,
                language=language,
                chat_id=chat_id if chat_id is not None else consumed.chat_id,
                thread_id=thread_id,
            )
        if consumed.kind in {
            "watch_candidate",
            "watch_schedule",
            "watch_confirm",
            "task_pause",
            "task_resume",
            "task_cancel",
        } and self._watch is not None:
            return await self._watch.handle_callback(
                kind=consumed.kind,
                verb=verb,
                payload=payload,
                actor_id=actor_id,
                language=language,
                chat_id=chat_id if chat_id is not None else consumed.chat_id,
                thread_id=thread_id,
            )
        if consumed.kind == REPLY_RETRY_KIND and verb == REPLY_RETRY_VERB:
            return await self._rerun_failed_turn(payload, language, reload_media=reload_media)
        if consumed.kind == "confirm_fact" and verb == "save":
            screen = await self._memory.save_confirmation(payload, actor_id, language)
            await self._bind_memory_follow_up(screen, chat_id)
            return CallbackOutcome(edit=screen, changed=True, toast=strings.MEMORY_SAVE)
        if consumed.kind == "confirm_fact" and verb == "skip":
            screen = await self._memory.skip_confirmation(payload, actor_id, language)
            return CallbackOutcome(edit=screen, changed=True, toast=strings.MEMORY_SKIP)
        if consumed.kind == "forget_fact" and verb in {"forget", "del"}:
            screen = await self._memory.forget_fact(payload, actor_id, language)
            await self._bind_memory_follow_up(screen, chat_id)
            return CallbackOutcome(edit=screen, changed=True)
        if consumed.kind == "memory_page" and verb == "page":
            screen = await self._memory.memory_screen(
                user_id=actor_id,
                chat_id=int(payload.get("chat_id") or consumed.chat_id),
                language=language,
                page=int(payload.get("page") or 0),
                grouped=bool(payload.get("grouped")),
            )
            await self._bind_memory_follow_up(screen, chat_id)
            return CallbackOutcome(edit=screen, changed=True)
        if consumed.kind == "settings_action":
            return await self._settings(payload, actor_id, language, verb)
        return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)

    async def _rerun_failed_turn(
        self, payload: dict, language: str, *, reload_media=None
    ) -> CallbackOutcome:
        strings = catalog(language)
        if self._turns is None:
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        raw = payload.get("request")
        if not isinstance(raw, dict):
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        try:
            request = turn_request_from_payload(raw)
        except (KeyError, TypeError, ValueError):
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        if reload_media is not None:
            request = await reload_media(request)
        result = await self._turns.handle(request)
        return CallbackOutcome(turn=result)

    async def _bind_memory_follow_up(self, screen, chat_id: int | None) -> None:
        """Keep Forget / Delete / page taps on the chat where the person just tapped."""
        if chat_id is None:
            return
        await self._memory.relocate_screen(screen, chat_id)

    async def _public(
        self,
        action,
        verb: str,
        actor_id: int,
        language: str,
        chat_id: int | None,
        thread_id: int,
        message_id: int | None = None,
    ) -> CallbackOutcome:
        strings = catalog(language)
        where_chat = chat_id if chat_id is not None else action.chat_id
        where_thread = thread_id if thread_id else action.thread_id
        if action.kind == "pick" and verb == "pick" and self._picker is not None:
            pick_language = str(action.payload.get("language") or language)
            if pick_language not in {"uk", "en"}:
                pick_language = language
            return await self._picker.choose(
                action.payload,
                language=pick_language,
                user_id=actor_id,
                chat_id=where_chat,
                thread_id=where_thread,
            )
        if action.kind == "news_action" and verb == "open" and self._picker is not None:
            news_language = str(action.payload.get("language") or language)
            return await self._picker.open(
                action.payload | {"language": news_language}, where_chat, where_thread
            )
        if action.kind == "steam_pick" and verb == "pick" and self._steam_news is not None:
            pick_language = str(action.payload.get("language") or language)
            if pick_language not in {"uk", "en"}:
                pick_language = language
            return await self._steam_news.choose(
                action.payload,
                language=pick_language,
                user_id=actor_id,
                chat_id=where_chat,
                thread_id=where_thread,
            )
        if action.kind == "steam_news_action" and verb == "open" and self._steam_news is not None:
            news_language = str(action.payload.get("language") or language)
            payload = dict(action.payload)
            payload["language"] = news_language
            return await self._steam_news.open(payload, where_chat, where_thread)
        if action.kind == "menu_action" and verb == "open" and self._menu is not None:
            menu_language = str(action.payload.get("language") or language)
            return await self._menu.open(action.payload | {"language": menu_language}, where_chat, where_thread)
        if action.kind == "catalog_browse" and verb == "open" and self._catalog_browse is not None:
            browse_language = str(action.payload.get("language") or language)
            payload = dict(action.payload)
            payload["language"] = browse_language
            return await self._catalog_browse.open(payload, where_chat, where_thread)
        if action.kind == TAROT_SPREAD_KIND and self._tarot_spread is not None:
            spread_language = str(action.payload.get("language") or language)
            if spread_language not in {"uk", "en"}:
                spread_language = language
            if verb == TAROT_ANALYSIS_VERB:
                if self._tarot_analysis is None:
                    return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
                return await self._tarot_analysis.analyze(
                    action,
                    language=spread_language,
                    actor_id=actor_id,
                    message_id=message_id,
                )
            return await self._tarot_spread.flip(
                action.payload,
                verb,
                action_id=action.id,
                language=spread_language,
                message_id=message_id,
                prompt_message_id=action.prompt_message_id,
            )
        if action.kind in {"todo_take", "todo_done"} and self._work is not None:
            if thread_id and action.thread_id != thread_id:
                return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
            todo_language = str(action.payload.get("language") or language)
            if todo_language not in {"uk", "en"}:
                todo_language = language
            return await self._work.handle_callback(
                kind=action.kind,
                verb=verb,
                payload=action.payload,
                actor_id=actor_id,
                language=todo_language,
                chat_id=where_chat,
                thread_id=where_thread,
                action_id=action.id,
            )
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
