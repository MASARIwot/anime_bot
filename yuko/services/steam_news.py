"""Official Steam news tool and café picker. Menu is the main UX."""

from __future__ import annotations

import html
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from yuko.domain.steam import (
    SteamNewsAsk,
    SteamNewsBoardKind,
    SteamNewsFeed,
    SteamNewsItem,
    SteamNewsNav,
    SteamNewsPick,
)
from yuko.domain.view import Button, CallbackOutcome, RichDocument, RichSection, Screen
from yuko.i18n import catalog
from yuko.integrations.steam import SteamLookup
from yuko.integrations.steam_news import (
    SteamNewsSource,
    looks_like_steam_news,
    parse_steam_news_ask,
)
from yuko.repositories.messages import MessageRepository
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.services.gap_notes import GapNoteService
from yuko.services.memory import callback_data
from yuko.services.rich_docs import plain

PICK_TTL = timedelta(days=7)
BOARD_LIMIT = 5


def escape(value: object) -> str:
    return html.escape(str(value or ""), quote=False)


class SteamNewsText(Protocol):
    """Reply-model Steam news call. Returns the formatted headline block."""

    async def as_text(
        self,
        *,
        query: str | None = None,
        language: str = "uk",
        limit: int = BOARD_LIMIT,
    ) -> str: ...


class RecordingSteamNewsTool:
    """Per-turn wrapper: remember headlines the reply model fetched."""

    def __init__(self, inner: SteamNewsText, recorded: list[str]) -> None:
        self._inner = inner
        self._recorded = recorded

    async def as_text(
        self,
        *,
        query: str | None = None,
        language: str = "uk",
        limit: int = BOARD_LIMIT,
    ) -> str:
        text = await self._inner.as_text(query=query, language=language, limit=limit)
        if text:
            self._recorded.append(text)
        return text


class SteamNewsCaller(Protocol):
    """Turn-time tool: named game or what's new. Never invents posts."""

    async def call(
        self,
        query: str | None = None,
        *,
        language: str = "uk",
        limit: int = BOARD_LIMIT,
    ) -> SteamNewsFeed: ...

    async def as_text(
        self,
        *,
        query: str | None = None,
        language: str = "uk",
        limit: int = BOARD_LIMIT,
    ) -> str: ...


class SteamNewsTool:
    """Fetch official Steam headlines for a named game or the seeded board."""

    def __init__(self, steam: SteamLookup, news: SteamNewsSource) -> None:
        self._steam = steam
        self._news = news

    async def call(
        self,
        query: str | None = None,
        *,
        language: str = "uk",
        limit: int = BOARD_LIMIT,
    ) -> SteamNewsFeed:
        needle = (query or "").strip()
        if not needle:
            return await self._news.seed_board(language=language, limit=limit)
        game = await self._steam.search(needle, language=language)
        if game is None:
            return SteamNewsFeed(
                items=(),
                language=language,
                query=needle,
                missed=True,
            )
        feed = await self._news.news_for_app(
            game.app_id,
            language=language,
            game_name=game.name,
            limit=limit,
        )
        return SteamNewsFeed(
            items=feed.items,
            language=language,
            query=needle,
            app_id=game.app_id,
            game_name=game.name,
            english_only=feed.english_only,
            missed=False,
        )

    async def as_text(
        self,
        *,
        query: str | None = None,
        language: str = "uk",
        limit: int = BOARD_LIMIT,
    ) -> str:
        feed = await self.call(query, language=language, limit=limit)
        return format_steam_news_context(feed, language=language)


def format_steam_news_context(feed: SteamNewsFeed, *, language: str) -> str:
    """Honest model context. Empty or English-only feeds are stated, never filled in."""
    english = (language or "").strip().lower() == "en"
    if feed.missed:
        subject = feed.query or feed.game_name or "?"
        if english:
            return (
                f"[Steam news lookup for {subject!r} found no store game. "
                "Say you could not find that game on Steam. Do not invent posts.]"
            )
        return (
            f"[Пошук новин Steam за {subject!r} не знайшов гру в магазині. "
            "Скажи чесно, що такої гри в Steam не знайшла. Не вигадуй пости.]"
        )
    if not feed.items:
        subject = feed.game_name or feed.query
        if english:
            target = f" for {subject}" if subject else ""
            return (
                f"[Official Steam news{target} returned no posts. "
                "Say the official feed is empty. Do not invent headlines.]"
            )
        target = f" для {subject}" if subject else ""
        return (
            f"[Офіційна стрічка новин Steam{target} порожня. "
            "Скажи, що офіційних постів немає. Не вигадуй заголовки.]"
        )
    lines: list[str] = []
    if english:
        title = feed.game_name or "seeded Steam games"
        lines.append(f"[Official Steam store news for {title}]")
        if feed.english_only:
            lines.append("The official feed is English-only.")
        lines.append("Use only these headlines. Do not invent posts.")
    else:
        title = feed.game_name or "ігор, про які вже питають"
        lines.append(f"[Офіційні новини Steam: {title}]")
        if feed.english_only:
            lines.append("Офіційна стрічка лише англійською.")
        lines.append("Бери лише ці заголовки. Не вигадуй пости.")
    for index, item in enumerate(feed.items, start=1):
        game = f"{item.game_name}: " if item.game_name and not feed.game_name else ""
        date = f" ({item.date_label})" if item.date_label else ""
        lines.append(f"{index}. {game}{item.title}{date}")
        if item.blurb:
            lines.append(f"   {item.blurb}")
        lines.append(f"   {item.url}")
    return "\n".join(lines)


class SteamNewsPickerService:
    """Board → pick → detail → back, like the anime ``/news`` picker."""

    def __init__(
        self,
        pending: PendingActionRepository,
        tool: SteamNewsCaller,
        messages: MessageRepository | None = None,
        gaps: GapNoteService | None = None,
    ) -> None:
        self._pending = pending
        self._tool = tool
        self._messages = messages
        self._gaps = gaps

    async def anime_board_button(
        self,
        *,
        chat_id: int,
        thread_id: int,
        language: str,
    ) -> Button:
        strings = catalog(language)
        stored = await self._pending.add(
            kind="steam_news_action",
            chat_id=chat_id,
            thread_id=thread_id,
            owner_user_id=None,
            expires_at=datetime.now(timezone.utc) + PICK_TTL,
            payload=SteamNewsNav(
                action="board",
                language=language,
                board=SteamNewsBoardKind.UNNAMED,
            ).as_payload(),
        )
        return Button(text=strings.STEAM_NEWS_ENTRY[:40], callback_data=callback_data(stored.id, "open"))

    async def screen_for_ask(
        self,
        ask: SteamNewsAsk,
        *,
        language: str,
        chat_id: int,
        thread_id: int = 0,
        user_id: int | None = None,
    ) -> Screen | None:
        if ask.named:
            feed = await self._tool.call(ask.query, language=language, limit=BOARD_LIMIT)
            if feed.missed and not ask.steam_cued:
                return None
            await self._note_feed(feed, language=language, user_id=user_id, chat_id=chat_id)
            return await self._board_screen(
                feed,
                language=language,
                chat_id=chat_id,
                thread_id=thread_id,
                board=SteamNewsBoardKind.NAMED,
                query=ask.query,
            )
        feed = await self._tool.call(None, language=language, limit=BOARD_LIMIT)
        await self._note_feed(feed, language=language, user_id=user_id, chat_id=chat_id)
        return await self._board_screen(
            feed,
            language=language,
            chat_id=chat_id,
            thread_id=thread_id,
            board=SteamNewsBoardKind.UNNAMED,
            query=None,
        )

    async def unnamed_screen(self, language: str, chat_id: int, thread_id: int = 0) -> Screen:
        ask = SteamNewsAsk(named=False, query=None, steam_cued=True)
        screen = await self.screen_for_ask(
            ask, language=language, chat_id=chat_id, thread_id=thread_id
        )
        assert screen is not None
        return screen

    async def _note_feed(
        self,
        feed: SteamNewsFeed,
        *,
        language: str,
        user_id: int | None,
        chat_id: int,
    ) -> None:
        if self._gaps is None or user_id is None:
            return
        try:
            await self._gaps.record_steam_news(
                feed,
                language=language,
                user_id=user_id,
                chat_id=chat_id,
            )
        except Exception:
            return

    async def open(
        self,
        payload: Mapping[str, Any],
        chat_id: int,
        thread_id: int = 0,
    ) -> CallbackOutcome:
        nav = SteamNewsNav.from_payload(payload)
        language = str(payload.get("language") or "uk")
        if language not in {"uk", "en"}:
            language = "uk"
        if nav is None:
            return CallbackOutcome(toast=catalog(language).CALLBACK_EXPIRED, alert=True)
        language = nav.language
        if nav.action == "board":
            return CallbackOutcome(
                edit=await self.unnamed_screen(language, chat_id, thread_id),
                changed=True,
            )
        if nav.action == "named" and nav.query:
            ask = SteamNewsAsk(named=True, query=nav.query, steam_cued=True)
            screen = await self.screen_for_ask(
                ask, language=language, chat_id=chat_id, thread_id=thread_id
            )
            if screen is None:
                screen = Screen(text=catalog(language).STEAM_NEWS_MISS.format(query=escape(nav.query)), html=True)
            return CallbackOutcome(edit=screen, changed=True)
        return CallbackOutcome(toast=catalog(language).CALLBACK_EXPIRED, alert=True)

    async def choose(
        self,
        payload: Mapping[str, Any],
        *,
        language: str,
        user_id: int,
        chat_id: int,
        thread_id: int = 0,
    ) -> CallbackOutcome:
        pick = SteamNewsPick.from_payload(payload)
        pick_language = pick.language if pick is not None else language
        if pick_language not in {"uk", "en"}:
            pick_language = "uk"
        if pick is None:
            return CallbackOutcome(toast=catalog(pick_language).CALLBACK_EXPIRED, alert=True)
        strings = catalog(pick_language)
        item = pick.item
        title = escape(item.title)
        game = escape(item.game_name)
        date = escape(item.date_label)
        blurb = escape(item.blurb)
        heading = f"<b>{title}</b>"
        if game:
            heading = f"<b>{game}</b>\n{heading}"
        lines = [heading]
        if date:
            lines.append(date)
        if blurb:
            lines.append(blurb)
        if item.url:
            lines.append(strings.STEAM_NEWS_STORE.format(url=escape(item.url)))
        if self._messages is not None:
            await self._messages.add(
                chat_id=chat_id,
                thread_id=thread_id,
                user_id=user_id,
                role="user",
                content=strings.STEAM_NEWS_CHOSEN.format(title=item.title),
            )
        back_action = "named" if pick.board is SteamNewsBoardKind.NAMED and pick.query else "board"
        back = await self._nav_button(
            text=strings.STEAM_NEWS_BACK,
            chat_id=chat_id,
            thread_id=thread_id,
            language=pick_language,
            action=back_action,
            board=pick.board,
            query=pick.query,
        )
        rows: list[tuple[Button, ...]] = []
        if item.url.startswith("http"):
            rows.append((Button(text=strings.STEAM_NEWS_OPEN[:40], url=item.url),))
        rows.append((back,))
        detail = Screen(
            text="\n".join(line for line in lines if line),
            rows=tuple(rows),
            html=True,
            rich=RichDocument(
                kind="steam_news",
                title=plain(item.title),
                intro=plain(item.game_name),
                sections=(
                    RichSection(
                        items=tuple(part for part in (item.date_label, item.blurb) if part),
                        links=((strings.STEAM_NEWS_OPEN, item.url),) if item.url else (),
                    ),
                ),
            ),
        )
        return CallbackOutcome(edit=detail, changed=True)

    async def _board_screen(
        self,
        feed: SteamNewsFeed,
        *,
        language: str,
        chat_id: int,
        thread_id: int,
        board: SteamNewsBoardKind,
        query: str | None,
    ) -> Screen:
        strings = catalog(language)
        if feed.missed:
            subject = escape(feed.query or query or "")
            return Screen(text=strings.STEAM_NEWS_MISS.format(query=subject), html=True)
        title = strings.STEAM_NEWS_TITLE
        if board is SteamNewsBoardKind.NAMED and feed.game_name:
            title = strings.STEAM_NEWS_NAMED_TITLE.format(game=escape(feed.game_name))
        notes: list[str] = [title]
        if feed.english_only:
            notes.append(strings.STEAM_NEWS_ENGLISH_ONLY)
        if not feed.items:
            notes.append(strings.STEAM_NEWS_EMPTY)
            return Screen(text="\n\n".join(notes), html=True)
        notes.append(strings.STEAM_NEWS_PICK)
        rows = await self._headline_buttons(
            feed.items,
            chat_id=chat_id,
            thread_id=thread_id,
            language=language,
            board=board,
            query=query,
            game_name=feed.game_name,
            app_id=feed.app_id,
        )
        items = tuple(self._board_line(item, named=board is SteamNewsBoardKind.NAMED) for item in feed.items)
        return Screen(
            text="\n\n".join(notes),
            rows=rows,
            html=True,
            rich=RichDocument(
                kind="steam_news",
                title=plain(title),
                intro=strings.STEAM_NEWS_PICK,
                sections=(RichSection(items=items),),
            ),
        )

    def _board_line(self, item: SteamNewsItem, *, named: bool) -> str:
        date = f" — {item.date_label}" if item.date_label else ""
        if named or not item.game_name:
            return f"{item.title}{date}"
        return f"{item.game_name}: {item.title}{date}"

    async def _headline_buttons(
        self,
        items: tuple[SteamNewsItem, ...],
        *,
        chat_id: int,
        thread_id: int,
        language: str,
        board: SteamNewsBoardKind,
        query: str | None,
        game_name: str,
        app_id: int | None,
    ) -> tuple[tuple[Button, ...], ...]:
        rows: list[tuple[Button, ...]] = []
        for item in items:
            stored = await self._pending.add(
                kind="steam_pick",
                chat_id=chat_id,
                thread_id=thread_id,
                owner_user_id=None,
                expires_at=datetime.now(timezone.utc) + PICK_TTL,
                payload=SteamNewsPick(
                    item=item,
                    language=language,
                    board=board,
                    query=query,
                    game_name=game_name or item.game_name,
                    app_id=app_id or item.app_id,
                ).as_payload(),
            )
            label = item.title if board is SteamNewsBoardKind.NAMED or not item.game_name else (
                f"{item.game_name}: {item.title}"
            )
            rows.append((Button(text=label[:40], callback_data=callback_data(stored.id, "pick")),))
        return tuple(rows)

    async def _nav_button(
        self,
        *,
        text: str,
        chat_id: int,
        thread_id: int,
        language: str,
        action: str,
        board: SteamNewsBoardKind,
        query: str | None,
    ) -> Button:
        stored = await self._pending.add(
            kind="steam_news_action",
            chat_id=chat_id,
            thread_id=thread_id,
            owner_user_id=None,
            expires_at=datetime.now(timezone.utc) + PICK_TTL,
            payload=SteamNewsNav(
                action=action,
                language=language,
                board=board,
                query=query,
            ).as_payload(),
        )
        return Button(text=text[:40], callback_data=callback_data(stored.id, "open"))


def steam_news_ask_from_text(text: str) -> SteamNewsAsk | None:
    return parse_steam_news_ask(text)


def reply_may_fetch_steam_news(text: str) -> bool:
    """The reply model may fetch Steam news only for a Steam / game news ask.

    Ordinary chat, including a line about Yuko herself, stays conversation.
    """
    return looks_like_steam_news(text)
