"""Presentation-ready screens built by services. No Telegram types."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import Enum


class PresentMode(str, Enum):
    """How to deliver a callback outcome relative to the tapped message.

    STACK — always send a new message (default; e.g. one-off anime posters).
    REPLACE — edit the source message when Telegram allows; otherwise delete it
    and send a replacement (catalog browse Далі / Меню / pick).
    """

    STACK = "stack"
    REPLACE = "replace"


@dataclass(frozen=True, slots=True)
class Button:
    text: str
    callback_data: str | None = None
    url: str | None = None
    style: str | None = None


@dataclass(frozen=True, slots=True)
class RichSection:
    """One heading plus a table, a list, or plain lines. Values are plain text."""

    heading: str = ""
    columns: tuple[str, ...] = ()
    rows: tuple[tuple[str, ...], ...] = ()
    items: tuple[str, ...] = ()
    links: tuple[tuple[str, str], ...] = ()
    # Search hits: (title, url, snippet). Rendered as one clickable numbered line each.
    results: tuple[tuple[str, str, str], ...] = ()
    # Latest releases: (title, url, meta, watch label, watch url, video label, video url).
    releases: tuple[tuple[str, str, str, str, str, str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class RichDocument:
    """Structured output rendered as a rich message, with HTML kept as fallback."""

    kind: str
    title: str
    intro: str = ""
    sections: tuple[RichSection, ...] = ()
    details_summary: str = ""
    details: str = ""
    sources: tuple[str, ...] = ()
    footer: str = ""


@dataclass(frozen=True, slots=True)
class Screen:
    text: str
    rows: tuple[tuple[Button, ...], ...] = ()
    html: bool = True
    deep_link_payload: str | None = None
    deep_link_label: str | None = None
    force_reply: bool = False
    force_reply_placeholder: str = ""
    rich: RichDocument | None = None
    disable_preview: bool = False


@dataclass(frozen=True, slots=True)
class ConfirmationPrompt:
    key: str
    value: str
    language: str
    origin_chat_id: int
    save_action_id: str
    skip_action_id: str
    sensitivity: str = "uncertain"


@dataclass(frozen=True, slots=True)
class TelegramCopy:
    chat_id: int
    message_id: int


@dataclass(frozen=True, slots=True)
class DeletionResult:
    copies: tuple[TelegramCopy, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class CallbackReply:
    """A new text message sent as a reply to the tapped message.

    ``settle`` is awaited once after the send: with the sent message id, or
    ``None`` when Telegram refused it. The service that built the reply keeps
    its state (cache, history, in-flight guard) consistent there.
    """

    text: str
    html: bool = False
    settle: Callable[[int | None], Awaitable[None]] | None = None


@dataclass(frozen=True, slots=True)
class CallbackOutcome:
    toast: str = ""
    alert: bool = False
    edit: Screen | None = None
    copies_to_delete: tuple[TelegramCopy, ...] = ()
    changed: bool = False
    post: Screen | None = None
    photo_url: str | None = None
    photo_file_id: str | None = None
    photo_path: str | None = None
    photo_caption: str | None = None
    follow_up: str | None = None
    cache_key: str | None = None
    present: PresentMode = PresentMode.STACK
    prompt: Screen | None = None
    prompt_ids: tuple[str, ...] = ()
    reply_prompt_id: str | None = None
    notice_chat_id: int | None = None
    notice_text: str | None = None
    notice_thread_id: int = 0
    # Warm disk cache for likely next media (e.g. catalog Далі) after deliver.
    prefetch_urls: tuple[str, ...] = ()
    # Tarot pager: never send a replacement message if the edit fails.
    edit_only: bool = False
    reply: CallbackReply | None = None
    # Full turn result from a «Ще раз» retry; the handler delivers it like a message turn.
    turn: object | None = None
