"""Named poll topics and leftover-ask matching. No I/O."""

from __future__ import annotations

import re
from dataclasses import dataclass

from yuko.domain.poll import PollDraft, normalize_draft

_BOT_NOISE = re.compile(
    r"@?\b(?:yuko|юко|yoko|youko|юка|йоко)(?:_bot)?\b",
    re.IGNORECASE,
)
_POLL_BOILERPLATE = re.compile(
    r"\b(?:опитування|голосування|polls?|зроби(?:мо)?|створи|запусти|кинь|"
    r"давай|проведи|можеш|будь ласка|please|make|create|start|run|draft|"
    r"меню|menu|кнопк\w*|кнопочк\w*|buttons?|текст\w*|text|фото|фотк\w*|"
    r"photos?|pictures?|images?)\b",
    re.IGNORECASE,
)
_GENERIC_LEFTOVER = re.compile(
    r"^(?:що\s+дивимось(?:\s+сьогодні|\s+ввечері)?|"
    r"що\s+дивимося(?:\s+сьогодні|\s+ввечері)?|"
    r"what(?:\s+are|\s+should)\s+we\s+watch(?:ing)?(?:\s+today)?|"
    r"сьогодні|ввечері|today)?$",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class NamedPollTopic:
    topic_id: str
    ask_pattern: re.Pattern[str]
    uk_question: str
    en_question: str
    uk_options: tuple[str, ...]
    en_options: tuple[str, ...]
    cover_tokens: tuple[str, ...]

    def matches_ask(self, ask: str) -> bool:
        return bool(self.ask_pattern.search(ask or ""))

    def draft(self, language: str) -> PollDraft | None:
        if language == "en":
            return normalize_draft(self.en_question, self.en_options, language="en")
        return normalize_draft(self.uk_question, self.uk_options, language="uk")

    def covers_draft(self, draft: PollDraft) -> bool:
        blob = " ".join((draft.question, *draft.options)).casefold()
        return any(token in blob for token in self.cover_tokens)


GENSHIN_CHARACTER_POLL = NamedPollTopic(
    topic_id="genshin_characters",
    ask_pattern=re.compile(r"геншин|геншін|genshin", re.IGNORECASE),
    uk_question="Хто з персонажів Genshin Impact краще?",
    en_question="Which Genshin Impact character is better?",
    uk_options=("Райден", "Фуріна", "Ху Тао", "Нахіда"),
    en_options=("Raiden", "Furina", "Hu Tao", "Nahida"),
    cover_tokens=(
        "genshin",
        "геншин",
        "геншін",
        "райден",
        "raiden",
        "фуріна",
        "фурина",
        "furina",
        "ху тао",
        "hu tao",
        "нахіда",
        "нахида",
        "nahida",
    ),
)

PRIMARCH_POLL = NamedPollTopic(
    topic_id="primarchs",
    ask_pattern=re.compile(r"примарх|прімарх|primarch", re.IGNORECASE),
    uk_question="Хто з Примархів краще?",
    en_question="Which Primarch is better?",
    uk_options=("Гілліман", "Магнус", "Ангрон", "Мортаріон"),
    en_options=("Guilliman", "Magnus", "Angron", "Mortarion"),
    cover_tokens=(
        "примарх",
        "прімарх",
        "primarch",
        "гілліман",
        "ґілліман",
        "guilliman",
        "магнус",
        "magnus",
        "ангрон",
        "анґрон",
        "angron",
        "мортаріон",
        "мортиріон",
        "mortarion",
    ),
)

NAMED_POLL_TOPICS: tuple[NamedPollTopic, ...] = (GENSHIN_CHARACTER_POLL, PRIMARCH_POLL)


def named_poll_topic(ask: str) -> NamedPollTopic | None:
    for topic in NAMED_POLL_TOPICS:
        if topic.matches_ask(ask):
            return topic
    return None


def named_poll_draft(ask: str, *, language: str = "uk") -> PollDraft | None:
    topic = named_poll_topic(ask)
    if topic is None:
        return None
    return topic.draft(language)


def draft_matches_ask(ask: str, draft: PollDraft) -> bool:
    topic = named_poll_topic(ask)
    if topic is None:
        return True
    return topic.covers_draft(draft)


def poll_ask_leftover(ask: str) -> str:
    cleaned = _BOT_NOISE.sub(" ", ask or "")
    cleaned = _POLL_BOILERPLATE.sub(" ", cleaned)
    return " ".join(cleaned.split()).strip(" ,.:;!?—-")


def poll_ask_uses_recent_chat(ask: str) -> bool:
    """Recent café lines may fill a bare poll, not a named-topic ask."""
    if named_poll_topic(ask) is not None:
        return False
    leftover = poll_ask_leftover(ask)
    if not leftover:
        return True
    return bool(_GENERIC_LEFTOVER.match(leftover))
