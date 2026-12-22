"""Decide which closed chat stretches are worth a durable summary. No I/O."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from yuko.domain.memory import Message

DISCUSSION_IDLE = timedelta(minutes=15)
IMPORTANT_SUBSTANCE_MIN = 4

_CHATTER = re.compile(
    r"^(?:"
    r"привіт(?:\s+всім)?|хай|здоров(?:енькі)?|здрастуй(?:те)?|"
    r"добр(?:ого ранку|идень|ий день|ивечір|аніч)|"
    r"дякую|спасибі|дяк|"
    r"ок(?:ей)?|добре|ясно|ага|угу|лол|кек|хм+|мм+|"
    r"ахах+|хаха+|ржу|"
    r"бувай|пака|пока|на добраніч|"
    r"hi|hello|hey|thanks|thank you|ok|okay|lol|bye|"
    r"\[photo\]|\[video\]|\[animation\]|"
    r"[+\-_.!?…]+"
    r")[\s!.?]*$",
    re.IGNORECASE,
)
_MEDIA_PREFIX = re.compile(r"^\[(?:photo|video|animation)\]\s*", re.IGNORECASE)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def line_body(content: str) -> str:
    return _MEDIA_PREFIX.sub("", (content or "").strip()).strip()


def is_chatter(content: str) -> bool:
    """True for greetings, acks, bare media markers, and other non-discussion lines."""
    body = line_body(content)
    if not body:
        return True
    if _CHATTER.match(body):
        return True
    letters = sum(char.isalpha() for char in body)
    return letters < 3


def substance_lines(rows: list[Message]) -> list[Message]:
    return [row for row in rows if row.content and not is_chatter(row.content)]


def is_important_discussion(rows: list[Message]) -> bool:
    """A stretch is worth remembering when it has enough non-chatter talk.

    Ambient hellos, thanks, and one-line reactions stay out. A café thread
    about a title, a plan, or a preference clears the bar even below the old
    80-line compaction gate.
    """
    return len(substance_lines(rows)) >= IMPORTANT_SUBSTANCE_MIN


def split_discussions(
    rows: list[Message],
    *,
    idle: timedelta = DISCUSSION_IDLE,
) -> list[list[Message]]:
    """Split chronological rows when the chat goes idle between lines."""
    if not rows:
        return []
    segments: list[list[Message]] = [[rows[0]]]
    for row in rows[1:]:
        previous = segments[-1][-1]
        gap = _aware(row.created_at) - _aware(previous.created_at)
        if gap >= idle:
            segments.append([row])
        else:
            segments[-1].append(row)
    return segments
