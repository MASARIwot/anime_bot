"""Decide when an open group talk with Yuko is worth a running summary. No I/O."""

from __future__ import annotations

import re

from yuko.domain.discussion import IMPORTANT_SUBSTANCE_MIN, is_chatter, line_body
from yuko.domain.memory import Message

# Same café name tokens the reply gate uses. Domain stays free of service imports.
_YUKO_NAME = re.compile(
    r"@?\b(?:yuko|юко|yoko|youko|юка|йоко)(?:_bot)?\b",
    re.IGNORECASE,
)


def is_group_chat_id(chat_id: int) -> bool:
    """Telegram group and supergroup ids are negative; private chats are positive."""
    return chat_id < 0


def mentions_yuko(content: str) -> bool:
    return bool(_YUKO_NAME.search(content or ""))


def is_group_talk_chatter(content: str) -> bool:
    """Greetings stay chatter even when they include her name («Юко, привіт»)."""
    if is_chatter(content):
        return True
    remainder = " ".join(_YUKO_NAME.sub(" ", line_body(content)).split())
    remainder = remainder.strip(" \t,.:;!?…-")
    return is_chatter(remainder)


def involves_yuko(rows: list[Message]) -> bool:
    """True when people addressed Yuko or she already joined the stretch."""
    for row in rows:
        if row.role == "assistant":
            return True
        if row.role == "user" and mentions_yuko(row.content):
            return True
    return False


class GroupTalkMemoryPolicy:
    """Policy for a running summary of an open group conversation with Yuko.

    Closed important discussions stay on `is_important_discussion`. This policy
    is the extra gate: the talk is still open, it happened in a group, people
    talked with Yuko, and there is enough non-chatter substance to remember.
    """

    def is_memorable(self, rows: list[Message], *, chat_id: int) -> bool:
        if not is_group_chat_id(chat_id):
            return False
        if not involves_yuko(rows):
            return False
        substance = [
            row for row in rows if row.content and not is_group_talk_chatter(row.content)
        ]
        return len(substance) >= IMPORTANT_SUBSTANCE_MIN
