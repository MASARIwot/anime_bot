"""Reply gate for one inbound message."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from yuko.domain.turn import TurnRequest

NAME_TRIGGER_KEYWORDS = (
    "yuko",
    "юко",
    "yoko",
    "youko",
    "юка",
    "йоко",
)

TRIGGER_KEYWORDS = (
    "аніме",
    "дивитись",
    "серія",
    "серіал",
    "манга",
    "рекомендуй",
    "порадь",
    "каву",
    "меню",
    "напій",
    "замовити",
    "чай",
    "що взяти",
    "що випити",
    "вже подивився",
    "вже подивилась",
    "дропнув",
    "дропнула",
    "10 з 10",
    "шедевр",
    "мотлох",
    "anime",
    "watch",
    "episode",
    "manga",
    "recommend",
    "coffee",
    "menu",
    "drink",
    "order",
    "tea",
    "anyone seen",
    "just finished",
    "dropped",
    "10/10",
    "mid",
    "google",
    "search",
    "news",
    "latest",
    "гугл",
    "пошукай",
    "новини",
)

KEYWORD_COOLDOWN = timedelta(seconds=30)
GROUP_TYPES = {"group", "supergroup"}


@dataclass(frozen=True, slots=True)
class GateDecision:
    should_reply: bool
    reason: str
    reply_context: str = ""
    name_ping: bool = False


class ReplyClock:
    """Per-chat cooldown for keyword chime-in, kept in process memory."""

    def __init__(self) -> None:
        self._last: dict[int, datetime] = {}

    def within(self, chat_id: int, window: timedelta = KEYWORD_COOLDOWN, *, now: datetime | None = None) -> bool:
        last = self._last.get(chat_id)
        if last is None:
            return False
        current = now or datetime.now()
        return current - last <= window

    def mark(self, chat_id: int, *, now: datetime | None = None) -> None:
        self._last[chat_id] = now or datetime.now()


def _mentions_bot(request: TurnRequest) -> bool:
    bot_name = (request.bot_username or "").lstrip("@").lower()
    for mention in request.mentions:
        if mention.user_id is not None and request.bot_id and mention.user_id == request.bot_id:
            return True
        if mention.username and bot_name and mention.username.lstrip("@").lower() == bot_name:
            return True
    if bot_name and f"@{bot_name}" in (request.text or "").lower():
        return True
    return False


def decide(
    request: TurnRequest,
    *,
    bot_snippet: str | None = None,
    replied_to_bot_message: bool = False,
    clock: ReplyClock | None = None,
    now: datetime | None = None,
) -> GateDecision:
    """Decide whether Yuko answers this message."""
    if request.chat_type == "private":
        return GateDecision(True, "private")

    if request.chat_type not in GROUP_TYPES:
        return GateDecision(False, "unsupported")

    replied_to_bot = bool(
        request.reply_to_message_id
        and (
            (request.bot_id and request.reply_to_user_id == request.bot_id)
            or replied_to_bot_message
            or bot_snippet
        )
    )
    if replied_to_bot and (
        (request.bot_id and request.reply_to_user_id == request.bot_id) or replied_to_bot_message or bot_snippet
    ):
        snippet = bot_snippet or ""
        context = f"[User replied to your message: '{snippet}']" if snippet else "[User replied to your message]"
        return GateDecision(True, "reply", context)

    if _mentions_bot(request):
        return GateDecision(True, "mention")

    lower = (request.text or "").lower()
    if any(name in lower for name in NAME_TRIGGER_KEYWORDS):
        return GateDecision(True, "name", name_ping=True)

    has_trigger = any(keyword in lower for keyword in TRIGGER_KEYWORDS)
    cooling = clock.within(request.chat_id, now=now) if clock is not None else False
    if has_trigger and not cooling:
        return GateDecision(True, "keyword")

    return GateDecision(False, "silent")
