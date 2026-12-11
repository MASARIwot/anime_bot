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
from yuko.repositories.messages import MessageRepository
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.services.memory import callback_data

PICK_TTL = timedelta(days=7)
CAPTION_LIMIT = 1024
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


def split_caption(caption: str, limit: int = CAPTION_LIMIT) -> tuple[str, str | None]:
    if len(caption) <= limit:
        return caption, None
    cut = caption.rfind("\n", 0, limit)
    if cut < limit // 2:
        cut = limit
    return caption[:cut], caption[cut:].lstrip()


class AnimePickerService:
    def __init__(
        self,
        pending: PendingActionRepository,
        anime: AnimeLookup,
        translator: Translator,
        messages: MessageRepository | None = None,
    ) -> None:
        self._pending = pending
        self._anime = anime
        self._translator = translator
        self._messages = messages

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
        if not shows:
            return Screen(text=strings.NEWS_EMPTY, html=True)
        rows = await self.buttons_for(shows, chat_id=chat_id, thread_id=thread_id, language=language)
        items = tuple(
            f"{show.get('title') or '?'} — {show.get('score') if show.get('score') is not None else ''}".strip()
            for show in shows
        )
        return Screen(
            text=f"{strings.NEWS_TITLE}\n\n{strings.NEWS_PICK}",
            rows=rows,
            html=True,
            rich=RichDocument(
                kind="anime",
                title=plain(strings.NEWS_TITLE),
                intro=strings.NEWS_PICK,
                sections=(RichSection(items=items),),
            ),
        )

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
        synopsis = str(show.get("synopsis") or "")
        if language == "uk" and synopsis:
            synopsis = await self._translator.translate(synopsis, language)
        title = escape(show.get("title"))
        score = escape(show.get("score") if show.get("score") is not None else "")
        body = escape(synopsis)
        if len(synopsis) >= LONG_SYNOPSIS:
            body = f"<blockquote expandable>{body}</blockquote>"
        lines = [f"<b>{title}</b> — {score}", body]
        if show.get("trailer_url"):
            lines.append(catalog(language).NEWS_TRAILER.format(url=escape(show.get("trailer_url"))))
        caption = "\n".join(line for line in lines if line)
        head, rest = split_caption(caption)
        if self._messages is not None:
            await self._messages.add(
                chat_id=chat_id,
                thread_id=thread_id,
                user_id=user_id,
                role="user",
                content=catalog(language).NEWS_CHOSEN.format(title=str(show.get("title") or "")),
            )
        image = show.get("image_url")
        cache_key = None
        if show.get("mal_id") is not None:
            cache_key = f"poster:{show.get('mal_id')}"
        trailer = ""
        if show.get("trailer_url"):
            trailer = catalog(language).NEWS_TRAILER.format(url=str(show.get("trailer_url")))
        detail = Screen(
            text=caption,
            html=True,
            rich=anime_document(
                str(show.get("title") or ""),
                str(show.get("score") if show.get("score") is not None else ""),
                synopsis,
                catalog(language).NEWS_TITLE,
                trailer,
            ),
        )
        if image:
            return CallbackOutcome(
                photo_url=str(image),
                photo_caption=head,
                follow_up=rest,
                cache_key=cache_key,
                changed=True,
                post=detail,
            )
        return CallbackOutcome(
            post=detail,
            follow_up=None,
            changed=True,
        )
