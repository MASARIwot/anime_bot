"""Reply gate for one inbound message."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from yuko.domain.catalog_browse import looks_like_catalog_browse
from yuko.domain.tarot import looks_like_tarot_spread
from yuko.domain.turn import TurnRequest
from yuko.services.cafe_aside import classify_group_aside
from yuko.services.cafe_flirt import decide_group_flirt_reply, looks_like_addressed_flirt
from yuko.services.polls import looks_like_poll_ask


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
    "погугли",
    "загугли",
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
# Unnamed group flirt answers are capped per chat. A few minutes is long
# enough to stop a pile-on, short enough that a later fresh come-on can land.
GROUP_FLIRT_COOLDOWN = timedelta(minutes=3)
# Unnamed swear / grammar asides share one per-chat cap. Same few-minute
# window as group flirts: long enough to stop a pile-on, short enough that
# a later clear miss can still land. Named asks stay on their own gates.
GROUP_ASIDE_COOLDOWN = timedelta(minutes=3)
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
    """Per-chat reply memory, kept in process memory.

    Keyword chime-in uses the last reply stamp. Unnamed group flirts use a
    separate last-flirt stamp plus the tease she already answered, so a
    catalog menu or name ping does not swallow the next real ask, and a
    repeat of the same flirt can be recognised as a repeat. Unnamed swear
    and grammar asides share a third stamp so those unsolicited lines
    cannot spam the room.
    """

    def __init__(self) -> None:
        self._last: dict[int, datetime] = {}
        self._last_group_flirt: dict[int, datetime] = {}
        self._last_group_flirt_text: dict[int, str] = {}
        self._last_group_aside: dict[int, datetime] = {}

    def within(self, chat_id: int, window: timedelta = KEYWORD_COOLDOWN, *, now: datetime | None = None) -> bool:
        last = self._last.get(chat_id)
        if last is None:
            return False
        current = now or datetime.now()
        return current - last <= window

    def mark(self, chat_id: int, *, now: datetime | None = None) -> None:
        self._last[chat_id] = now or datetime.now()

    def group_flirt_cooling(
        self,
        chat_id: int,
        window: timedelta = GROUP_FLIRT_COOLDOWN,
        *,
        now: datetime | None = None,
    ) -> bool:
        last = self._last_group_flirt.get(chat_id)
        if last is None:
            return False
        current = now or datetime.now()
        return current - last <= window

    def last_group_flirt_text(self, chat_id: int) -> str | None:
        return self._last_group_flirt_text.get(chat_id)

    def mark_group_flirt(self, chat_id: int, text: str, *, now: datetime | None = None) -> None:
        stamp = now or datetime.now()
        self._last_group_flirt[chat_id] = stamp
        self._last_group_flirt_text[chat_id] = text

    def group_aside_cooling(
        self,
        chat_id: int,
        window: timedelta = GROUP_ASIDE_COOLDOWN,
        *,
        now: datetime | None = None,
    ) -> bool:
        last = self._last_group_aside.get(chat_id)
        if last is None:
            return False
        current = now or datetime.now()
        return current - last <= window

    def mark_group_aside(self, chat_id: int, *, now: datetime | None = None) -> None:
        self._last_group_aside[chat_id] = now or datetime.now()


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

    # A tarot spread / deal is a directed café ask, including unnamed
    # «розклади карти таро» / «розкидай таро». Skip the keyword cooldown like catalog menus.
    if looks_like_tarot_spread(request.text or ""):
        return GateDecision(True, "tarot")

    # Poll and button-menu asks are directed café requests, including unnamed
    # «зроби опитування хто з них краще» and «зроби меню з кнопочками».
    if looks_like_poll_ask(request.text or ""):
        return GateDecision(True, "poll")

    # Unnamed flirt / come-on that is still spoken *to* her (ти, любчику…).
    # Skip the 45s keyword cooldown: this is directed address, like a name ping.
    # The flirt decision is about the line: a fresh addressed come-on replies;
    # a repeat, the same tease, or a pile-on stays silent. Name, mention,
    # reply-to-bot, and catalog asks already returned above.
    if looks_like_addressed_flirt(request.text or ""):
        last_answered = clock.last_group_flirt_text(request.chat_id) if clock is not None else None
        cooling = clock.group_flirt_cooling(request.chat_id, now=now) if clock is not None else False
        if decide_group_flirt_reply(
            request.text or "",
            last_answered=last_answered,
            cooling=cooling,
        ):
            return GateDecision(True, "flirt")
        return GateDecision(False, "silent")

    # Only clear directed asks (recommend / search / news…), not ambient topic nouns.
    has_trigger = any(keyword in lower for keyword in DIRECTED_ASK_KEYWORDS)
    cooling = clock.within(request.chat_id, now=now) if clock is not None else False
    if has_trigger and not cooling:
        return GateDecision(True, "keyword")

    # Unnamed clear swear or obvious grammar. Shared per-chat cap so the
    # café does not react to every such line. Name, mention, reply-to-bot,
    # catalog, flirt, and directed keywords already returned above.
    aside = classify_group_aside(request.text or "")
    if aside is not None:
        aside_cooling = clock.group_aside_cooling(request.chat_id, now=now) if clock is not None else False
        if not aside_cooling:
            return GateDecision(True, aside)
        return GateDecision(False, "silent")

    return GateDecision(False, "silent")
