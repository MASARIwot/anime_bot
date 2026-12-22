"""Typed poll drafts and send payloads. No Telegram or I/O types."""

from __future__ import annotations

import re
from dataclasses import dataclass

from yuko.domain.view import Screen

QUESTION_MAX = 300
OPTION_MAX = 100
OPTION_MIN = 2
OPTION_LIMIT = 6

_QUESTION_PREFIX = re.compile(
    r"^(?:питання|question)\s*[:\-–]\s*",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class PollDraft:
    question: str
    options: tuple[str, ...]
    language: str = "uk"

    def as_payload(self) -> dict[str, object]:
        return {
            "question": self.question,
            "options": list(self.options),
            "language": self.language,
        }

    @classmethod
    def from_payload(cls, payload: dict | None) -> PollDraft | None:
        if not payload:
            return None
        question = str(payload.get("question") or "").strip()
        raw_options = payload.get("options") or ()
        options = tuple(str(item).strip() for item in raw_options if str(item).strip())
        language = str(payload.get("language") or "uk")
        if language not in {"uk", "en"}:
            language = "uk"
        cleaned = normalize_draft(question, options, language=language)
        return cleaned


@dataclass(frozen=True, slots=True)
class PollSend:
    chat_id: int
    question: str
    options: tuple[str, ...]
    thread_id: int = 0
    is_anonymous: bool = False
    reply_to_message_id: int | None = None


@dataclass(frozen=True, slots=True)
class PollPrompt:
    """Draft UI. Handlers render it; services do not send it."""

    screen: Screen
    prompt_ids: tuple[str, ...] = ()
    reply_id: str | None = None
    force_reply: Screen | None = None
    photo_url: str | None = None
    photo_title: str | None = None


def normalize_draft(
    question: str,
    options: tuple[str, ...] | list[str],
    *,
    language: str = "uk",
) -> PollDraft | None:
    cleaned_question = " ".join((question or "").split()).strip()
    cleaned_question = _QUESTION_PREFIX.sub("", cleaned_question, count=1).strip()[:QUESTION_MAX]
    seen: set[str] = set()
    cleaned_options: list[str] = []
    for raw in options:
        option = " ".join(str(raw or "").split()).strip()[:OPTION_MAX]
        key = option.casefold()
        if not option or key in seen:
            continue
        seen.add(key)
        cleaned_options.append(option)
        if len(cleaned_options) >= OPTION_LIMIT:
            break
    if not cleaned_question or len(cleaned_options) < OPTION_MIN:
        return None
    lang = language if language in {"uk", "en"} else "uk"
    return PollDraft(question=cleaned_question, options=tuple(cleaned_options), language=lang)
