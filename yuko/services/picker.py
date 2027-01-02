"""Anime picker whose show snapshot lives in Postgres pending actions."""

from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone
from typing import Any

from yuko.agents.translate import Translator
from yuko.domain.view import Button, CallbackOutcome, RichDocument, RichSection, Screen
from yuko.services.rich_docs import anime_document, plain
from yuko.i18n import catalog
from yuko.integrations.anime import AnimeLookup
from yuko.integrations.melvoice_channel import supplement_post_releases
from yuko.integrations.mikai import format_melvoice_news_block, release_list_lines
from yuko.repositories.messages import MessageRepository
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.services.memory import callback_data
from yuko.services.steam_news import SteamNewsPickerService

PICK_TTL = timedelta(days=7)
LONG_SYNOPSIS = 180


def escape(value: object) -> str:
    return html.escape(str(value or ""), quote=False)


def snapshot_show(show: dict[str, Any]) -> dict[str, Any]:
    return {
        "mal_id": show.get("mal_id"),
        "title": show.get("title") or "",
        "score": show.get("score"),
        "status": show.get("status") or "",
        "synopsis": show.get("synopsis") or "",
        "url": show.get("url") or "",
        "image_url": show.get("image_url"),
        "trailer_url": show.get("trailer_url"),
    }


class AnimePickerService:
    def __init__(
        self,
        pending: PendingActionRepository,
        anime: AnimeLookup,
        translator: Translator,
        messages: MessageRepository | None = None,
        steam_news: SteamNewsPickerService | None = None,
        melvoice_channel: object | None = None,
    ) -> None:
        self._pending = pending
        self._anime = anime
        self._translator = translator
        self._messages = messages
        self._steam_news = steam_news
        self._melvoice_channel = melvoice_channel

    async def _nav_button(
        self,
        *,
        text: str,
        chat_id: int,
        thread_id: int,
        language: str,
        action: str,
    ) -> Button:
        stored = await self._pending.add(
            kind="news_action",
            chat_id=chat_id,
            thread_id=thread_id,
            owner_user_id=None,
            expires_at=datetime.now(timezone.utc) + PICK_TTL,
            payload={"action": action, "language": language},
        )
        return Button(text=text[:40], callback_data=callback_data(stored.id, "open"))

    async def buttons_for(
        self,
        shows: list[dict[str, Any]],
        *,
        chat_id: int,
        thread_id: int,
        language: str,
    ) -> tuple[tuple[Button, ...], ...]:
        rows: list[tuple[Button, ...]] = []
        for show in shows:
            if show.get("mal_id") is None:
                continue
            stored = await self._pending.add(
                kind="pick",
                chat_id=chat_id,
                thread_id=thread_id,
                owner_user_id=None,
                expires_at=datetime.now(timezone.utc) + PICK_TTL,
                payload={"show": snapshot_show(show), "language": language},
            )
            title = str(show.get("title") or "?")[:40]
            rows.append((Button(text=title, callback_data=callback_data(stored.id, "pick")),))
        return tuple(rows)

    async def news_screen(
        self, language: str, chat_id: int, thread_id: int = 0, limit: int = 5
    ) -> Screen:
        strings = catalog(language)
        shows = await self._anime.currently_airing(limit=limit)
        steam_row: tuple[Button, ...] | None = None
        if self._steam_news is not None:
            steam_row = (
                await self._steam_news.anime_board_button(
                    chat_id=chat_id, thread_id=thread_id, language=language
                ),
            )
        releases = await self._melvoice_releases()
        block = format_melvoice_news_block(releases, language)
        release_rows = tuple(
            (
                item["title"],
                item["url"],
                item["meta"],
                item["watch_label"],
                item["watch_url"],
                item["video_label"],
                item["video_url"],
            )
            for item in release_list_lines(releases[:5], language)
        )
        if not shows:
            rows = (steam_row,) if steam_row is not None else ()
            text = strings.NEWS_EMPTY if not block else f"{strings.NEWS_EMPTY}\n\n{block}"
            return Screen(
                text=text,
                rows=rows,
                html=True,
                disable_preview=bool(block),
                rich=(
                    RichDocument(
                        kind="anime",
                        title=plain(strings.NEWS_EMPTY),
                        sections=(
                            RichSection(
                                heading=(
                                    "Latest Melodic Voice releases"
                                    if language == "en"
                                    else "Останні релізи Melodic Voice"
                                ),
                                releases=release_rows,
                            ),
                        ),
                        footer="Data: mikai.me" if language == "en" else "Дані: mikai.me",
                    )
                    if block
                    else None
                ),
            )
        rows = list(await self.buttons_for(shows, chat_id=chat_id, thread_id=thread_id, language=language))
        if steam_row is not None:
            rows.append(steam_row)
        items = tuple(
            (
                f"{show.get('title') or '?'} — {show.get('score')}"
                if show.get("score") is not None
                and str(show.get("score")).strip() not in {"", "N/A"}
                else str(show.get("title") or "?")
            )
            for show in shows
        )
        text = f"{strings.NEWS_TITLE}\n\n{strings.NEWS_PICK}"
        if block:
            text = f"{text}\n\n{block}"
        sections = [RichSection(items=items)]
        if block:
            sections.append(
                RichSection(
                    heading=(
                        "Latest Melodic Voice releases"
                        if language == "en"
                        else "Останні релізи Melodic Voice"
                    ),
                    releases=release_rows,
                )
            )
        return Screen(
            text=text,
            rows=tuple(rows),
            html=True,
            disable_preview=bool(block),
            rich=RichDocument(
                kind="anime",
                title=plain(strings.NEWS_TITLE),
                intro=strings.NEWS_PICK,
                sections=tuple(sections),
                footer=("Data: mikai.me" if language == "en" else "Дані: mikai.me") if block else "",
            ),
        )

    async def _melvoice_releases(self) -> list[dict[str, Any]]:
        posted = getattr(self._melvoice_channel, "latest_post_releases", None)
        if callable(posted):
            try:
                rows = await posted(limit=5)
            except Exception:
                rows = None
            if rows is not None:
                return await supplement_post_releases(list(rows), self._anime)
        fetch = getattr(self._anime, "latest_team_releases", None)
        if not callable(fetch):
            return []
        try:
            rows = await fetch(limit=5)
        except Exception:
            return []
        found = list(rows or [])
        attach = getattr(self._melvoice_channel, "attach", None)
        if not found or not callable(attach):
            return found
        try:
            linked = await attach(found)
        except Exception:
            return found
        return list(linked or found)

    async def airing_screen(
        self,
        shows: list[dict[str, Any]],
        *,
        language: str,
        chat_id: int,
        thread_id: int = 0,
    ) -> Screen | None:
        rows = await self.buttons_for(shows, chat_id=chat_id, thread_id=thread_id, language=language)
        if not rows:
            return None
        return Screen(text="", rows=rows, html=True)

    async def open(self, payload: dict[str, Any], chat_id: int, thread_id: int = 0) -> CallbackOutcome:
        language = str(payload.get("language") or "uk")
        if language not in {"uk", "en"}:
            language = "uk"
        action = str(payload.get("action") or "")
        if action == "home":
            return CallbackOutcome(
                edit=await self.news_screen(language, chat_id, thread_id),
                changed=True,
            )
        return CallbackOutcome(toast=catalog(language).CALLBACK_EXPIRED, alert=True)

    async def choose(
        self,
        payload: dict[str, Any],
        *,
        language: str,
        user_id: int,
        chat_id: int,
        thread_id: int = 0,
    ) -> CallbackOutcome:
        show = payload.get("show")
        if not isinstance(show, dict) or not show.get("title"):
            return CallbackOutcome(toast=catalog(language).CALLBACK_EXPIRED, alert=True)
        strings = catalog(language)
        synopsis = str(show.get("synopsis") or "")
        if language == "uk" and synopsis:
            synopsis = await self._translator.translate(synopsis, language)
        title = escape(show.get("title"))
        score = escape(show.get("score") if show.get("score") is not None else "")
        body = escape(synopsis)
        if len(synopsis) >= LONG_SYNOPSIS:
            body = f"<blockquote expandable>{body}</blockquote>"
        lines = [f"<b>{title}</b> — {score}", body]
        image = show.get("image_url")
        if image:
            lines.append(strings.NEWS_POSTER.format(url=escape(image)))
        if show.get("trailer_url"):
            lines.append(strings.NEWS_TRAILER.format(url=escape(show.get("trailer_url"))))
        caption = "\n".join(line for line in lines if line)
        if self._messages is not None:
            await self._messages.add(
                chat_id=chat_id,
                thread_id=thread_id,
                user_id=user_id,
                role="user",
                content=strings.NEWS_CHOSEN.format(title=str(show.get("title") or "")),
            )
        trailer = ""
        if show.get("trailer_url"):
            trailer = strings.NEWS_TRAILER.format(url=str(show.get("trailer_url")))
        back = await self._nav_button(
            text=strings.NEWS_BACK,
            chat_id=chat_id,
            thread_id=thread_id,
            language=language,
            action="home",
        )
        detail = Screen(
            text=caption,
            rows=((back,),),
            html=True,
            rich=anime_document(
                str(show.get("title") or ""),
                str(show.get("score") if show.get("score") is not None else ""),
                synopsis,
                strings.NEWS_TITLE,
                trailer,
            ),
        )
        return CallbackOutcome(edit=detail, changed=True)
