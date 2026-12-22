"""Decide who one group line is addressed to: Yuko, another member, or the room. No I/O.

Every group rule that asks "is this for her?" (flirt, directed keyword, short
follow-up, grammar hint) reads one verdict from here instead of guessing on its
own. The gate supplies the two facts that need state: whether the line replies
to one of her stored messages, and whether her presence window with this person
is still open.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from yuko.domain.addressing import YUKO, BotAddress
from yuko.domain.turn import Mention, TurnRequest

# A nameless follow-up inside the presence window must stay a short reaction
# («а чому?», «а щось коротше?»). A long line is the person talking to the room.
FOLLOW_UP_MAX_WORDS = 12

_LETTERS = "A-Za-zА-ЯҐЄІЇа-яґєії'’"
_CAPITALIZED = rf"[A-ZА-ЯҐЄІЇ][{_LETTERS}]{{1,20}}"

# A capitalized word set off by commas as a vocative: «Оль, …», «…, Петре?»,
# «…, Сашко, …». Mid-sentence capitals without a comma (titles, places) stay out.
_LEADING_VOCATIVE = re.compile(rf"^\s*({_CAPITALIZED})\s*[,!]")
_TRAILING_VOCATIVE = re.compile(rf",\s*({_CAPITALIZED})\s*[?!.…)]*\s*$")
_INNER_VOCATIVE = re.compile(rf",\s*({_CAPITALIZED})\s*,")

# Capitalized openers that are not somebody's name: interjections, discourse
# words, greetings, room calls, and the affectionate forms people use for her.
_NOT_A_NAME = frozenset(
    {
        "ну", "так", "ой", "ох", "ах", "ех", "ага", "угу", "ок", "окей", "добре", "ладно",
        "слухай", "слухайте", "дивись", "дивіться", "чекай", "стоп", "блін", "бля", "капець",
        "привіт", "привітик", "хай", "вітаю", "доброго", "добрий", "дякую", "дяк", "спасибі",
        "вибач", "вибачте", "пробач", "будь", "дай", "давай", "скажи", "порадь", "глянь",
        "ні", "не", "так-так", "мда", "хм", "лол", "кек", "ахах", "хаха", "жесть", "клас",
        "люди", "народ", "хлопці", "дівчата", "друзі", "всі", "усі", "всім", "усім", "панове",
        "мила", "милий", "люба", "любий", "любчику", "любонько", "красуне", "красуню",
        "сонечко", "серденько", "зайчику", "кицю", "кохана", "коханий", "дорогенька",
        "oh", "ok", "okay", "well", "so", "yes", "no", "hey", "hi", "hello", "thanks", "lol",
        "guys", "everyone", "folks", "babe", "baby", "darling", "honey", "sweetheart", "cutie",
    }
)

# Lines that speak to the whole room, not to one person or to her.
_ROOM_CALL = re.compile(
    r"(?<!\w)(?:всім|усім|вас\s+(?:усіх|всіх)|народ|люди|хлопці|дівчата|друзі|панове|"
    r"everyone|everybody|guys|folks|all\s+of\s+you)(?!\w)",
    re.IGNORECASE,
)


class Addressee(StrEnum):
    YUKO = "yuko"
    OTHER_MEMBER = "other_member"
    ROOM = "room"


class AddressSignal(StrEnum):
    """The strongest cue behind a verdict, in precedence order."""

    REPLY = "reply"
    MENTION = "mention"
    NAME = "name"
    OTHER_REPLY = "other_reply"
    OTHER_MENTION = "other_mention"
    OTHER_NAME = "other_name"
    ROOM_CALL = "room_call"
    FOLLOW_UP = "follow_up"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class AddressVerdict:
    addressee: Addressee
    signal: AddressSignal

    @property
    def is_yuko(self) -> bool:
        return self.addressee is Addressee.YUKO

    @property
    def is_other_member(self) -> bool:
        return self.addressee is Addressee.OTHER_MEMBER


class AddresseeResolver:
    """Classify a group line as addressed to Yuko, to another member, or to the room.

    Precedence: a reply to her, an @mention of her, her name; then a reply to,
    @mention of, or vocative for someone else; then a call to the whole room;
    then a short follow-up while her presence window with this person is open.
    Everything else is the room.
    """

    def __init__(self, address: BotAddress = YUKO, *, follow_up_max_words: int = FOLLOW_UP_MAX_WORDS) -> None:
        self._address = address
        self._follow_up_max_words = follow_up_max_words

    def resolve(
        self,
        request: TurnRequest,
        *,
        replied_to_bot: bool = False,
        presence_open: bool = False,
    ) -> AddressVerdict:
        text = request.text or ""
        if replied_to_bot:
            return AddressVerdict(Addressee.YUKO, AddressSignal.REPLY)
        if self.mentions_bot(request):
            return AddressVerdict(Addressee.YUKO, AddressSignal.MENTION)
        if self._address.names(text):
            return AddressVerdict(Addressee.YUKO, AddressSignal.NAME)
        if self._replies_to_other_member(request):
            return AddressVerdict(Addressee.OTHER_MEMBER, AddressSignal.OTHER_REPLY)
        if any(self._is_other_member(request, mention) for mention in request.mentions):
            return AddressVerdict(Addressee.OTHER_MEMBER, AddressSignal.OTHER_MENTION)
        if names_another_member(text):
            return AddressVerdict(Addressee.OTHER_MEMBER, AddressSignal.OTHER_NAME)
        if _ROOM_CALL.search(text):
            return AddressVerdict(Addressee.ROOM, AddressSignal.ROOM_CALL)
        if presence_open and len(text.split()) <= self._follow_up_max_words:
            return AddressVerdict(Addressee.YUKO, AddressSignal.FOLLOW_UP)
        return AddressVerdict(Addressee.ROOM, AddressSignal.NONE)

    def mentions_bot(self, request: TurnRequest) -> bool:
        """True when an entity or the raw text carries her @handle or her user id."""
        bot_name = _handle(request.bot_username)
        for mention in request.mentions:
            if mention.user_id is not None and request.bot_id and mention.user_id == request.bot_id:
                return True
            if mention.username and bot_name and _handle(mention.username) == bot_name:
                return True
        return self._address.handles(request.text, bot_name)

    @staticmethod
    def _replies_to_other_member(request: TurnRequest) -> bool:
        if request.reply_to_message_id is None or request.reply_to_user_id is None:
            return False
        # In a forum topic Telegram sets the topic's opening service message as
        # the reply target of every plain message. That is not a reply to anyone.
        if request.thread_id and request.reply_to_message_id == request.thread_id:
            return False
        if request.bot_id and request.reply_to_user_id == request.bot_id:
            return False
        return request.reply_to_user_id != request.user_id

    @staticmethod
    def _is_other_member(request: TurnRequest, mention: Mention) -> bool:
        if mention.user_id is not None:
            return mention.user_id not in {request.bot_id, request.user_id}
        if mention.username:
            own = {_handle(request.bot_username), _handle(request.username)}
            return _handle(mention.username) not in own
        return False


def names_another_member(text: str) -> bool:
    """True when the line calls someone by name in the vocative («Оль, …», «…, Петре?»)."""
    for pattern in (_LEADING_VOCATIVE, _TRAILING_VOCATIVE, _INNER_VOCATIVE):
        match = pattern.search(text or "")
        if match is not None and match.group(1).lower() not in _NOT_A_NAME:
            return True
    return False


def _handle(name: str | None) -> str:
    return (name or "").lstrip("@").lower()


ADDRESSEE = AddresseeResolver()
