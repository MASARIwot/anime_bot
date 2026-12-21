"""Presentation-ready screens built by services. No Telegram types."""

from __future__ import annotations

from dataclasses import dataclass, field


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
class CallbackOutcome:
    toast: str = ""
    alert: bool = False
    edit: Screen | None = None
    copies_to_delete: tuple[TelegramCopy, ...] = ()
    changed: bool = False
    post: Screen | None = None
    photo_url: str | None = None
    photo_file_id: str | None = None
    photo_caption: str | None = None
    follow_up: str | None = None
    cache_key: str | None = None
    # Prefer editing the callback message (editMessageMedia / edit text) and
    # only send a new message when Telegram rejects the edit.
    edit_in_place: bool = False
    prompt: Screen | None = None
    prompt_ids: tuple[str, ...] = ()
    reply_prompt_id: str | None = None
    notice_chat_id: int | None = None
    notice_text: str | None = None
    notice_thread_id: int = 0
