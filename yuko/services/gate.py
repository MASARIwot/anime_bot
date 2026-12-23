"""Reply gate for one inbound message."""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta

from yuko.domain.addressee import ADDRESSEE, AddressSignal
from yuko.domain.addressing import YUKO
from yuko.domain.catalog_browse import looks_like_catalog_browse
from yuko.domain.replied import RepliedBotMessage
from yuko.domain.tarot import looks_like_tarot_spread
from yuko.domain.turn import TurnRequest
from yuko.services.cafe_aside import looks_like_obvious_grammar
from yuko.services.cafe_flirt import decide_group_flirt_reply, looks_like_flirt
from yuko.services.cafe_swear import looks_like_clear_swear
from yuko.services.polls import looks_like_poll_ask
from yuko.services.presence import ConversationPresence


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


def _whole_phrase_pattern(phrases: tuple[str, ...]) -> re.Pattern[str]:
    """Match any phrase as a whole word or whole phrase."""
    parts = [
        re.escape(phrase).replace(r"\ ", r"\s+")
        for phrase in sorted(phrases, key=len, reverse=True)
    ]
    return re.compile(rf"(?<!\w)(?:{'|'.join(parts)})(?!\w)", re.IGNORECASE)


_DIRECTED_ASK = _whole_phrase_pattern(DIRECTED_ASK_KEYWORDS)


def looks_like_directed_keyword(text: str) -> bool:
    """True when the line uses a directed-ask keyword as a whole word or phrase."""
    return bool(_DIRECTED_ASK.search(text or ""))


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

KEYWORD_COOLDOWN = timedelta(seconds=45)
# Follow-up flirts are capped per chat. A few minutes is long enough to stop a
# pile-on, short enough that a later fresh come-on can land.
GROUP_FLIRT_COOLDOWN = timedelta(minutes=3)
# Canned flirt lines a chat heard recently; the picker skips them.
RECENT_FLIRT_REPLIES = 6
# Grammar hints are rare: one per chat every few hours, one per person a day.
GRAMMAR_CHAT_COOLDOWN = timedelta(hours=6)
GRAMMAR_USER_COOLDOWN = timedelta(hours=24)
# One swear remark per chat in a short window, so a burst gets one reaction.
SWEAR_CHAT_COOLDOWN = timedelta(minutes=3)
GROUP_TYPES = {"group", "supergroup"}
_VISUAL_KINDS = frozenset({"photo", "video", "animation"})
_VISUAL_MARKERS = ("[photo]", "[video]", "[animation]")


@dataclass(frozen=True, slots=True)
class GateDecision:
    should_reply: bool
    reason: str
    name_ping: bool = False


class ReplyClock:
    """Per-chat reply memory, kept in process memory.

    Keyword chime-in uses the last reply stamp. Follow-up flirts use a
    separate last-flirt stamp plus the tease she already answered, so a
    catalog menu or name ping does not swallow the next real ask, and a
    repeat of the same flirt can be recognised as a repeat. The canned flirt
    lines a chat heard recently are kept so the next pick is a fresh one.
    Grammar hints keep per-chat and per-person stamps so they stay rare.
    """

    def __init__(self) -> None:
        self._last: dict[int, datetime] = {}
        self._last_group_flirt: dict[int, datetime] = {}
        self._last_group_flirt_text: dict[int, str] = {}
        self._recent_flirt_replies: dict[int, deque[str]] = {}
        self._last_grammar_chat: dict[int, datetime] = {}
        self._last_grammar_user: dict[tuple[int, int], datetime] = {}
        self._last_swear_chat: dict[int, datetime] = {}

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

    def recent_flirt_replies(self, chat_id: int) -> tuple[str, ...]:
        return tuple(self._recent_flirt_replies.get(chat_id, ()))

    def note_flirt_reply(self, chat_id: int, reply: str) -> None:
        recent = self._recent_flirt_replies.setdefault(chat_id, deque(maxlen=RECENT_FLIRT_REPLIES))
        recent.append(reply)

    def grammar_hint_allowed(self, chat_id: int, user_id: int, *, now: datetime | None = None) -> bool:
        current = now or datetime.now()
        last_chat = self._last_grammar_chat.get(chat_id)
        if last_chat is not None and current - last_chat <= GRAMMAR_CHAT_COOLDOWN:
            return False
        last_user = self._last_grammar_user.get((chat_id, user_id))
        return last_user is None or current - last_user > GRAMMAR_USER_COOLDOWN

    def mark_grammar_hint(self, chat_id: int, user_id: int, *, now: datetime | None = None) -> None:
        stamp = now or datetime.now()
        self._last_grammar_chat[chat_id] = stamp
        self._last_grammar_user[(chat_id, user_id)] = stamp

    def swear_reaction_allowed(self, chat_id: int, *, now: datetime | None = None) -> bool:
        last = self._last_swear_chat.get(chat_id)
        if last is None:
            return True
        current = now or datetime.now()
        return current - last > SWEAR_CHAT_COOLDOWN

    def mark_swear_reaction(self, chat_id: int, *, now: datetime | None = None) -> None:
        self._last_swear_chat[chat_id] = now or datetime.now()


def addresses_bot(request: TurnRequest) -> bool:
    """True when the user @mentions the bot or calls her by a name form (Юко / Юкочко…)."""
    return ADDRESSEE.mentions_bot(request) or YUKO.names(request.text)


def _clean_tag_reason(text: str) -> str:
    cleaned = YUKO.strip(text)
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
    replied: RepliedBotMessage | None = None,
    replied_to_bot_message: bool = False,
    clock: ReplyClock | None = None,
    presence: ConversationPresence | None = None,
    now: datetime | None = None,
) -> GateDecision:
    """Decide whether Yuko answers this message.

    In groups, ``domain/addressee.py`` settles who the line is for, once. A
    line for her opens (reply, mention, name, short follow-up). A line for
    another member stays out of every unnamed path. Named directed asks
    (catalog menu, tarot, poll) open on their own phrase match.
    """
    if request.chat_type == "private":
        return GateDecision(True, "private")

    if request.chat_type not in GROUP_TYPES:
        return GateDecision(False, "unsupported")

    replied_to_bot = bool(
        request.reply_to_message_id
        and (
            (request.bot_id and request.reply_to_user_id == request.bot_id)
            or replied_to_bot_message
            or replied is not None
        )
    )
    presence_open = (
        presence.is_open(request.chat_id, request.thread_id, request.user_id, now=now)
        if presence is not None
        else False
    )
    verdict = ADDRESSEE.resolve(request, replied_to_bot=replied_to_bot, presence_open=presence_open)

    if verdict.signal is AddressSignal.REPLY:
        return GateDecision(True, "reply")

    if verdict.signal is AddressSignal.MENTION:
        return GateDecision(True, "mention")

    if verdict.signal is AddressSignal.NAME:
        return GateDecision(True, "name", name_ping=True)

    text = request.text or ""

    # Named catalog menus (Genshin, Primarchs, …) are directed café asks.
    # Bare «меню» stays silent. Skip the 45s keyword cooldown so two set
    # menus in a row still open.
    if looks_like_catalog_browse(text):
        return GateDecision(True, "catalog")

    # A tarot spread / deal is a directed café ask, including unnamed
    # «розклади карти таро» / «розкидай таро». Skip the keyword cooldown like catalog menus.
    if looks_like_tarot_spread(text):
        return GateDecision(True, "tarot")

    # Poll and button-menu asks are directed café requests, including unnamed
    # «зроби опитування хто з них краще» and «зроби меню з кнопочками».
    if looks_like_poll_ask(text):
        return GateDecision(True, "poll")

    # «Оль, ти така гарна», «які новини, Петре?», a reply to Сашко: not hers.
    # A reply that only carries мат can still get the rare swear remark: the
    # comment is attached to a post, and the swear is spoken to the room.
    if verdict.is_other_member:
        if (
            verdict.signal is AddressSignal.OTHER_REPLY
            and not request.forward_label
            and looks_like_clear_swear(text)
            and (clock is None or clock.swear_reaction_allowed(request.chat_id, now=now))
        ):
            return GateDecision(True, "swear")
        return GateDecision(False, "other_member")

    if verdict.signal is AddressSignal.FOLLOW_UP:
        # A flirt inside her presence window answers from the canned tier pool.
        # The same tease again, or a pile-on while the chat is on the last
        # flirt answer, stays quiet instead of reaching the model.
        if looks_like_flirt(text):
            last_answered = clock.last_group_flirt_text(request.chat_id) if clock is not None else None
            cooling = clock.group_flirt_cooling(request.chat_id, now=now) if clock is not None else False
            if decide_group_flirt_reply(text, last_answered=last_answered, cooling=cooling):
                return GateDecision(True, "flirt")
            return GateDecision(False, "silent")
        return GateDecision(True, "follow_up")

    # Only clear directed asks (recommend / search / news…), not ambient topic nouns.
    # Whole words only, so newspaper / research / pollen stay quiet.
    cooling = clock.within(request.chat_id, now=now) if clock is not None else False
    if looks_like_directed_keyword(text) and not cooling:
        return GateDecision(True, "keyword")

    # A rare café remark for clear мат spoken to the room.
    if (
        not request.forward_label
        and looks_like_clear_swear(text)
        and (clock is None or clock.swear_reaction_allowed(request.chat_id, now=now))
    ):
        return GateDecision(True, "swear")

    # A rare Ukrainian grammar hint for a line spoken to the room.
    if looks_like_obvious_grammar(text) and not request.forward_label:
        allowed = clock.grammar_hint_allowed(request.chat_id, request.user_id, now=now) if clock is not None else True
        if allowed:
            return GateDecision(True, "grammar")

    return GateDecision(False, "silent")
