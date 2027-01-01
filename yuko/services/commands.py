"""Command responses that do not belong to the ordinary turn pipeline."""

from __future__ import annotations

import html
import logging

from yuko.agents.search_take import SearchTakeWriter
from yuko.domain.search_take import SearchTakePolicy
from yuko.domain.user import User
from yuko.i18n import catalog
from yuko.integrations.anime import AnimeLookup
from yuko.integrations.web_search import WebSearch
from yuko.repositories.menu import MenuRepository
from yuko.repositories.moderation import ModerationRepository
from yuko.repositories.ops import OpsRepository
from yuko.repositories.users import UserRepository
from yuko.services.gap_notes import GapNoteService
from yuko.services.language import choose_language, reference_language
from yuko.services.privacy import PrivacyService
from yuko.settings import ConfigLoader

logger = logging.getLogger(__name__)


class CommandService:
    def __init__(
        self,
        *,
        users: UserRepository,
        privacy: PrivacyService,
        menu: MenuRepository,
        ops: OpsRepository,
        moderation: ModerationRepository,
        anime: AnimeLookup | None = None,
        web: WebSearch | None = None,
        feedback_chat_id: int | None = None,
        moderation_chat_id: int | None = None,
        privacy_service: PrivacyService | None = None,
        config: ConfigLoader | None = None,
        gaps: GapNoteService | None = None,
        search_take: SearchTakeWriter | None = None,
        take_policy: SearchTakePolicy | None = None,
    ) -> None:
        self._users = users
        self._privacy = privacy
        self._menu = menu
        self._ops = ops
        self._moderation = moderation
        self._anime = anime
        self._web = web
        self._config = config
        if config is not None:
            self.feedback_chat_id = (
                config.feedback_chat_id if feedback_chat_id is None else feedback_chat_id
            )
            self.moderation_chat_id = (
                config.moderation_chat_id if moderation_chat_id is None else moderation_chat_id
            )
        else:
            self.feedback_chat_id = feedback_chat_id
            self.moderation_chat_id = moderation_chat_id
        self._privacy_service = privacy_service or privacy
        self._gaps = gaps
        self._search_take = search_take
        self._take_policy = take_policy or SearchTakePolicy()

    async def remember_staff_copy(self, *, chat_id: int, message_id: int, user_id: int, kind: str) -> None:
        await self._privacy_service.record_copy(
            chat_id=chat_id, message_id=message_id, user_id=user_id, kind=kind
        )

    async def language_for(
        self,
        user_id: int,
        text: str,
        language_code: str | None,
        *,
        chat_type: str | None = None,
    ) -> str:
        user = await self._users.get(user_id)
        preferred = user.preferred_language if user else None
        return choose_language(
            text,
            preferred=preferred,
            language_code=language_code,
            chat_type=chat_type,
        )

    async def reference_language(self, user_id: int, requested: str | None = None) -> str:
        user = await self._users.get(user_id)
        preferred = user.preferred_language if user else None
        return reference_language(preferred=preferred, requested=requested)

    async def start(self, *, chat_type: str, language: str, payload: str | None) -> str:
        strings = catalog(language)
        if chat_type == "private":
            # Deep-link destinations are opened later. The welcome still shows.
            _ = payload
            return strings.START_PRIVATE
        return strings.START_GROUP

    async def help(self, *, chat_type: str, language: str) -> str:
        strings = catalog(language)
        if chat_type == "private":
            return strings.HELP_PRIVATE
        return strings.HELP_GROUP

    async def privacy(self, language: str) -> str:
        return catalog(language).PRIVACY

    async def set_language(self, user_id: int, argument: str, language: str) -> str:
        choice = argument.strip().lower()
        strings = catalog(language)
        if choice not in {"uk", "en"}:
            return strings.LANGUAGE_USAGE
        await self._users.set_preferred_language(user_id, choice)
        return catalog(choice).LANGUAGE_SET.format(language=choice)

    async def opt_out(self, user_id: int, language: str) -> str:
        await self._privacy.set_opt_out(user_id, True)
        return catalog(language).OPT_OUT

    async def opt_in(self, user_id: int, language: str) -> str:
        await self._privacy.set_opt_out(user_id, False)
        return catalog(language).OPT_IN

    async def idea(self, *, user_id: int, chat_id: int, body: str, language: str) -> tuple[str, str | None]:
        strings = catalog(language)
        text = body.strip()
        if not text:
            return strings.IDEA_PROMPT, None
        await self._ops.add_feedback(user_id=user_id, chat_id=chat_id, body=text)
        if self._gaps is not None:
            try:
                await self._gaps.record_capability_ask(text, user_id=user_id, chat_id=chat_id)
            except Exception:
                pass
        return strings.IDEA_THANKS, text

    async def menu(self, language: str) -> str:
        strings = catalog(language)
        items = await self._menu.list_all()
        if not items:
            return strings.MENU_EMPTY
        lines = [strings.MENU_TITLE]
        current = None
        for item in items:
            if item.section != current:
                current = item.section
                lines.append(f"\n<b>{html.escape(item.section)}</b>")
            lines.append(
                f"{html.escape(item.name)} — {html.escape(item.price)}\n{html.escape(item.description)}"
            )
        return "\n".join(lines)

    async def news(self, language: str) -> str:
        strings = catalog(language)
        if self._anime is None:
            return strings.NEWS_EMPTY
        shows = await self._anime.currently_airing(limit=5)
        if not shows:
            return strings.NEWS_EMPTY
        lines = [strings.NEWS_TITLE]
        for show in shows:
            title = html.escape(str(show.get("title") or ""))
            raw_score = show.get("score")
            score = "" if raw_score is None else str(raw_score).strip()
            if score and score != "N/A":
                lines.append(f"{title} — {html.escape(score)}")
            else:
                lines.append(title)
        return "\n".join(lines)

    async def search_screen(self, query: str, language: str):
        from yuko.domain.view import Screen
        from yuko.services.rich_docs import search_document

        strings = catalog(language)
        if not query.strip():
            return Screen(text=strings.SEARCH_USAGE, html=True, disable_preview=True)
        if self._web is None:
            return Screen(text=strings.SEARCH_EMPTY, html=True, disable_preview=True)
        found = await self._web.results(query.strip(), limit=5)
        take = await self._grounded_take(found, language)
        text = self._format_search(query, found, language, take)
        if not found:
            return Screen(text=text, html=True, disable_preview=True)
        results = []
        for item in found:
            title = str(item.get("title") or "")
            snippet = str(item.get("snippet") or "")
            url = str(item.get("url") or "")
            results.append((title or url, url, snippet))
        return Screen(
            text=text,
            html=True,
            disable_preview=True,
            rich=search_document(
                strings.SEARCH_TITLE.format(query=query.strip()),
                results,
                intro=take,
            ),
        )

    async def search(self, query: str, language: str) -> str:
        strings = catalog(language)
        if not query.strip():
            return strings.SEARCH_USAGE
        if self._web is None:
            return strings.SEARCH_EMPTY
        found = await self._web.results(query.strip(), limit=5)
        take = await self._grounded_take(found, language)
        return self._format_search(query, found, language, take)

    async def _grounded_take(self, found: list[dict[str, str]], language: str) -> str:
        """One Yuko sentence from snippets. A miss keeps the source list as-is."""
        snippets = self._take_policy.snippets_from_hits(found)
        if self._search_take is None or not snippets:
            return ""
        try:
            candidate = await self._search_take.write(snippets=snippets, language=language)
        except Exception:
            logger.info("Search take unavailable")
            return ""
        return self._take_policy.accept(candidate, snippets=snippets) or ""

    def _format_search(
        self,
        query: str,
        found: list[dict[str, str]],
        language: str,
        take: str,
    ) -> str:
        strings = catalog(language)
        if not found:
            return strings.SEARCH_EMPTY
        lines: list[str] = []
        if take:
            lines.append(html.escape(take))
            lines.append("")
        lines.append(strings.SEARCH_TITLE.format(query=html.escape(query.strip())))
        for index, item in enumerate(found, start=1):
            title = html.escape(str(item.get("title") or ""))
            snippet = html.escape(str(item.get("snippet") or ""))
            url = str(item.get("url") or "").strip()
            label = f"{index}. {title}".strip() if title else f"{index}."
            if url:
                href = html.escape(url, quote=True)
                lines.append(f'\n<a href="{href}"><b>{label}</b></a>')
            else:
                lines.append(f"\n<b>{label}</b>")
            if snippet:
                lines.append(snippet)
        return "\n".join(lines)

    async def report(
        self,
        *,
        chat_id: int,
        thread_id: int,
        reporter_id: int,
        reporter_name: str,
        reported_user_id: int | None,
        reported_name: str,
        reported_message_id: int | None,
        excerpt: str,
        reason: str,
        language: str,
        has_reply: bool,
    ) -> tuple[str, str | None]:
        strings = catalog(language)
        if not has_reply or reported_user_id is None:
            return strings.REPORT_NEED_REPLY, None
        reported: User | None = await self._users.get(reported_user_id)
        opted_out = bool(reported and reported.opted_out)
        # Triage and staff buttons belong to a later step. The case is stored now.
        await self._moderation.create_report(
            chat_id=chat_id,
            thread_id=thread_id,
            reporter_user_id=reporter_id,
            reported_user_id=reported_user_id,
            reported_message_id=reported_message_id,
            reason=reason or None,
            reported_excerpt=excerpt[:300],
            reported_opted_out=opted_out,
            analysis=None,
        )
        staff = strings.REPORT_STAFF.format(
            reporter=html.escape(reporter_name or str(reporter_id)),
            reported=html.escape(reported_name or str(reported_user_id)),
            reason=html.escape(reason or "—"),
            excerpt=html.escape(excerpt[:300]),
        )
        return strings.REPORT_ACK, staff
