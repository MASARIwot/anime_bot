"""Reply gate for one inbound message."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from yuko.domain.catalog_browse import looks_like_catalog_browse
from yuko.domain.turn import TurnRequest
from yuko.services.cafe_flirt import looks_like_addressed_flirt


NAME_TRIGGER_KEYWORDS = (
    "yuko",
    "юко",
    "yoko",
    "youko",
    "юка",
    "йоко",
)

# Directed asks without @/name. Casual nouns like "coffee" / anime asides stay silent.
DIRECTED_ASK_KEYWORDS = (
    "рекомендуй",
    "порадь",
    "що взяти",
    "що випити",
    "recommend",
    "google",
    "search",
    "news",
    "latest",
    "гугл",
    "пошукай",
    "новини",
    "що нового",
    "what's new",
    "whats new",
    "опитування",
    "голосування",
    "poll",
)

# Kept for tests / callers that still import the old name.
TRIGGER_KEYWORDS = DIRECTED_ASK_KEYWORDS

# Hints that a person is asking for moderation help. Used by tests and copy;
# Support itself opens only from /report or /moderate.
CLEAR_REPORT_HINTS = (
    "спам",
    "spam",
    "скарж",
    "поскарж",
    "report",
    "/report",
    "модерац",
    "moderate",
    "/moderate",
    "заблокуй",
    "забань",
    "забанити",
    "бан ",
    " ban",
    "kick",
    "кік",
    "флуд",
    "flood",
    "образ",
    "abuse",
    "погроз",
    "threat",
    "реклама",
    "advert",
    "harass",
    "травля",
)

_BOT_NAME_NOISE = re.compile(
    r"@?\b(?:yuko|юко|yoko|youko|юка|йоко)(?:_bot)?\b",
    re.IGNORECASE,
)

KEYWORD_COOLDOWN = timedelta(seconds=45)
GROUP_TYPES = {"group", "supergroup"}
_VISUAL_KINDS = frozenset({"photo", "video", "animation"})
_VISUAL_MARKERS = ("[photo]", "[video]", "[animation]")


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


def addresses_bot(request: TurnRequest) -> bool:
    """True when the user @mentions the bot or uses a name trigger (Юко / Yuko…)."""
    if _mentions_bot(request):
        return True
    lower = (request.text or "").lower()
    return any(name in lower for name in NAME_TRIGGER_KEYWORDS)


def _clean_tag_reason(text: str) -> str:
    cleaned = _BOT_NAME_NOISE.sub(" ", text or "")
    return " ".join(cleaned.lower().split())


def looks_like_clear_report(text: str) -> bool:
    """True when the user is clearly filing a Support report (not a photo ask)."""
    cleaned = _clean_tag_reason(text)
    if not cleaned:
        return False
    return any(hint in cleaned for hint in CLEAR_REPORT_HINTS)


def reply_has_visual_media(request: TurnRequest) -> bool:
    """True when this turn already has (or replies to) photo/video media."""
    if request.media_kind in _VISUAL_KINDS:
        return True
    if request.media_bytes or request.media_bytes_list:
        return True
    reply = (request.reply_text or "").lower()
    return any(marker in reply for marker in _VISUAL_MARKERS)


def is_moderation_tag_request(request: TurnRequest) -> bool:
    """Ordinary chat never auto-opens Support.

    A bare name ping, a reply, or a poll correction is café conversation even
    when the message quotes someone else. A person who wants staff review uses
    ``/report`` or ``/moderate``. Flood, bots, and suspicious joins stay on
    their own automatic detectors.
    """
    _ = request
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

    # Named catalog menus (Genshin, Primarchs, …) are directed café asks.
    # Bare «меню» stays silent. Skip the 45s keyword cooldown so two set
    # menus in a row still open.
    if looks_like_catalog_browse(request.text or ""):
        return GateDecision(True, "catalog")

    # Unnamed flirt / come-on that is still spoken *to* her (ти, любчику…).
    # Skip the 45s keyword cooldown: this is directed address, like a name ping.
    if looks_like_addressed_flirt(request.text or ""):
        return GateDecision(True, "flirt")

    # Only clear directed asks (recommend / search / news…), not ambient topic nouns.
    has_trigger = any(keyword in lower for keyword in DIRECTED_ASK_KEYWORDS)
    cooling = clock.within(request.chat_id, now=now) if clock is not None else False
    if has_trigger and not cooling:
        return GateDecision(True, "keyword")

    return GateDecision(False, "silent")
