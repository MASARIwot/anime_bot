"""Tarot spread asks, seeds, and deterministic deals. No I/O."""

from __future__ import annotations

import hashlib
import random
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from yuko.domain.forecast import asks_for_odds

_BOT_NOISE = re.compile(
    r"@?\b(?:yuko|юко|yoko|youko|юка|йоко)(?:_bot)?\b",
    re.IGNORECASE,
)
# «кинь мені, будь ласка, таро»: the commas around a politeness phrase are not a clause break.
_POLITENESS = re.compile(r"[,\s]*\b(?:будь\s+ласка|please|pls|плз)\b[,\s]*", re.IGNORECASE)
_POLL_NOISE = re.compile(r"\b(?:опитування|голосування|polls?)\b", re.IGNORECASE)
_MENU_NOISE = re.compile(r"\b(?:меню|каталог|список|menu|list|board)\b", re.IGNORECASE)

# Words and single punctuation marks. A punctuation mark ends a clause, so a
# request word after a comma («таро це фігня, давай краще кави») is not a deal.
_TOKEN = re.compile(r"[\w'’ʼ-]+|[^\w\s]")
_QUOTE_MARKS = frozenset("«»\"“”„'")
# «розклад» is also a bus schedule and «тягнути» is any pull, so these stems
# only count next to a tarot noun.
_SPREAD_CUE = re.compile(
    r"(?:"
    r"розклад\w*|розклас\w*|розкид\w*|розкин\w*|"
    r"витягн\w*|витягай\w*|тягн\w*|тягни|"
    r"погада\w*|гада\w*|поворож\w*|ворожи\w*|"
    r"spread|reading|deal|draw|pull"
    r")",
    re.IGNORECASE,
)
# Short asks that only make sense as a deal next to the tarot noun.
_REQUEST_WORD = re.compile(
    r"(?:кинь|кидай|кинути|зроби|зробиш|зробити|давай|дай|хочу|глянь|подивись|подивися|do)",
    re.IGNORECASE,
)
_TIME_WORDS = frozenset(
    {"сьогодні", "завтра", "день", "тиждень", "місяць", "рік", "ніч",
     "today", "tomorrow", "week", "month", "year"}
)
_TIME_LEADS = frozenset({"на", "for"})
# The only words allowed between a request word and «таро».
_DEAL_FILLER = re.compile(
    r"(?:мені|нам|мене|нас|для|одну|один|одна|три|\d+|карт\w*|на|по|ще|ну|"
    r"швиденько|швидко|"
    r"me|us|a|an|the|one|three|cards?|of|for)",
    re.IGNORECASE,
)
_MAX_DEAL_FILLERS = 4
_TAROT_WORD = re.compile(r"(?:таро|tarot)", re.IGNORECASE)
# Long deal verbs only: a one-letter slip such as «рлзкинь» next to «таро»
# is still a deal. Short request words («кинь», «дай») stay exact.
_FUZZY_DEAL_FORMS = (
    "розкинь",
    "розкиньте",
    "розкидай",
    "розкидайте",
    "розклади",
    "розкладіть",
    "розкласти",
    "розклад",
    "витягни",
    "витягніть",
    "витягай",
    "погадай",
    "погадайте",
    "поворожи",
    "spread",
    "reading",
)
_FUZZY_DEAL_MIN_LEN = 6
# Right after a spread, an imperative deal verb alone («а тепер розкидай») asks
# for a new deal: the tarot noun is already on the table. Exact forms only:
# «розклад» (a timetable) and «розкидає» are one edit away.
_FOLLOW_UP_DEAL_FORMS = frozenset({
    "розкинь",
    "розкиньте",
    "розкидай",
    "розкидайте",
    "розклади",
    "розкладіть",
    "витягни",
    "витягніть",
    "погадай",
    "погадайте",
    "поворожи",
    "перекинь",
    "redeal",
    "reshuffle",
})
_FOLLOW_UP_DEAL_AGAIN = re.compile(r"\b(?:deal|draw)\s+(?:again|another|more|new)\b", re.IGNORECASE)
_NEGATIONS = frozenset({"не", "don't", "dont", "not", "never"})
# «не треба розкидати таро»: a modal between the negation and the deal verb.
_NEGATED_MODALS = frozenset({"треба", "потрібно", "варто", "можна"})
# Words that may follow a bare follow-up deal verb besides the deal fillers.
_FOLLOW_UP_FILLERS = frozenset({"раз", "знову", "заново", "again"})
# Without a tarot noun, only an imperative deal verb directly before a card noun
# counts («розкинь карти», «витягни мені одну карту»). «картоплю», «картинку»,
# «на карті», «картка» and «credit cards» are not card nouns in this position.
_CARD_DEAL_VERB = (
    r"(?:розклади|розкладіть|розкинь|розкиньте|розкидай|розкидайте|розкласти|"
    r"погадай|погадайте|витягни|витягніть|тягни|тягніть|draw|pull)"
)
_CARD_FILLER = r"(?:мені|нам|на|одну|три|me|us|a|one|three|\d)"
_CARD_NOUN = r"(?:карт(?:а|и|у|ою|ами|ах)?|cards?)"
_CARD_DEAL = re.compile(
    rf"\b{_CARD_DEAL_VERB}(?:\s+{_CARD_FILLER})*\s+{_CARD_NOUN}\b",
    re.IGNORECASE,
)
_TAROT_LORE = re.compile(
    r"\b(?:історі\w*|що\s+таке|чому|звідки|як\s+працю\w*|значенн\w*|означа\w*|"
    r"history|what\s+is|why|meaning)\b",
    re.IGNORECASE,
)
_ONE_CARD = re.compile(
    r"\b(?:"
    r"одн\w*\s+карт[уа]|"
    r"(?:витягн|тягн|тягни)\w*(?:\s+мені)?\s+карт[уа]|"
    r"one\s+card|"
    r"(?:draw|pull)\s+(?:me\s+)?(?:a\s+)?card"
    r")\b",
    re.IGNORECASE,
)
_DAILY_CARD = re.compile(
    r"\b(?:карт[аиу]\s+дня|card\s+of\s+the\s+day|daily\s+card)\b",
    re.IGNORECASE,
)
_QUESTION_WORD = re.compile(
    r"(?:що|чи|як|коли|де|куди|хто|кого|кому|скільки|який|яка|яке|які|якою|яким|якого|"
    r"чого|чим|навіщо|нащо|чому|what|how|when|where|who|which|why)",
    re.IGNORECASE,
)
# English yes/no questions open with an auxiliary, so it only counts at a clause start.
_YES_NO_AUX = re.compile(
    r"(?:will|would|should|shall|is|are|am|do|does|did|can|could)",
    re.IGNORECASE,
)
_YES_NO_WORDS = frozenset({"чи"})
_SENTENCE_END = frozenset(".!?")
QUESTION_MAX_CHARS = 80

THREE_CARD_COUNT = 3
ONE_CARD_COUNT = 1

# Used by the summary builder (spreads are hash-seeded, not model-written).
SPREAD_READING_GUIDANCE = (
    "Read Past / Now / Next together. Name the tension and the next step. "
    "Do not repeat each card gloss. Keep Ukrainian. Keep it short."
)

SPREAD_TTL_DAYS = 7
# How long after a spread a bare deal verb («розкидай») still means a new deal.
FOLLOW_UP_DEAL_WINDOW = timedelta(minutes=30)
TAROT_SPREAD_KIND = "tarot_spread"
# Callback verb for «Аналіз Юко» on the same ``tarot_spread`` action as the pager.
TAROT_ANALYSIS_VERB = "a"
# A second ask from the same person in a group inside this window gets a short
# line instead of another photo.
GROUP_REPEAT_WINDOW = timedelta(minutes=2)

# Bare /taro or /taro@username, with optional trailing args.
_TARO_COMMAND = re.compile(r"^/taro(?:@[A-Za-z0-9_]+)?(?:\s|$)", re.IGNORECASE)
_TARO_DAILY_ARG = re.compile(
    r"^/taro(?:@[A-Za-z0-9_]+)?\s+(?:день|дня|day|daily)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class TarotSpreadAsk:
    count: int
    raw_text: str = ""
    daily: bool = False
    # The asker wants probabilities («по вірогідностям»); the cards give none.
    odds: bool = False
    # An imperative re-deal verb («розкидай», «розкинь», "deal again"): a new deal
    # even inside the group repeat window, unless the same ask is repeated.
    redeal: bool = False

    @property
    def repeat_key(self) -> str:
        """The ask's words, case-folded: «Розкидай!» and «розкидай» are the same ask."""
        return " ".join(re.findall(r"\w+", self.raw_text.casefold()))


class YesNoPolarity(StrEnum):
    """What a yes/no question is asking the cards to support."""

    FAVORABLE = "favorable"
    UNFAVORABLE = "unfavorable"
    NEUTRAL = "neutral"


@dataclass(frozen=True, slots=True)
class TarotQuestion:
    """What the asker wants answered, quoted back next to the reading."""

    text: str
    yes_no: bool

    @property
    def collective(self) -> bool:
        return is_collective_question(self.text)

    @property
    def polarity(self) -> YesNoPolarity:
        """Whether a yes/no ask names a good outcome, a bad one, or neither."""
        return yes_no_polarity(self.text)


# «в Україні», «у Львові», "in Ukraine": a capitalized place after a preposition.
_PLACE = re.compile(r"(?<![\w'’ʼ])(?:[вуВУ]|in|In)\s+[A-ZА-ЯІЇЄҐ][\w'’ʼ-]+")
_GROUP = re.compile(
    r"(?<![\w'’ʼ])(?:"
    r"світ|світі|світу|світом|країн\w*|держав\w*|місто|місті|міста|"
    r"люд\w*|народ\w*|суспільств\w*|мир|"
    r"ми|нас|нам|нами|наш\w*|"
    r"world|country|nation|city|people|society|we|us|our"
    r")(?![\w'’ʼ])",
    re.IGNORECASE,
)
# First person singular and second person: a question about the asker or the listener.
_PERSONAL = re.compile(
    r"(?<![\w'’ʼ])(?:"
    r"я|мене|мені|мною|мій|моя|моє|мої|мого|моєї|моєму|моїй|моїм|моїх|"
    r"ти|тебе|тобі|тобою|твій|твоя|твоє|твої|твого|твоєї|твоєму|твоїй|твоїм|твоїх|"
    r"ви|вас|вам|вами|ваш\w*|"
    r"i|me|my|mine|myself|you|your|yours|yourself"
    r")(?![\w'’ʼ])",
    re.IGNORECASE,
)


# A yes/no ask about a bad result: failure, a loss, a flop.
# Lose-forms only: «програє», «програш», «програла», «програвати».
# Not «програма», «програміст», or «програмування».
_UNFAVORABLE_OUTCOME = re.compile(
    r"(?<![\w'’ʼ])(?:"
    r"провал\w*|невдач\w*|невдал\w*|зірв\w*|"
    r"програ(?:ти|ю|єш|є|ємо|єте|ють|в|ла|ло|ли)|"
    r"програва(?:ти|ю|єш|є|ємо|єте|ють|в|ла|ло|ли)|"
    r"програватим(?:у|еш|е|емо|ете|уть)|"
    r"програш\w*|програн\w*|"
    r"fail(?:s|ed|ure|ing)?|unsuccessful|loss(?:es)?|"
    r"flop(?:s|ped)?|lose|loses|losing|lost"
    r")(?![\w'’ʼ])",
    re.IGNORECASE,
)
# A yes/no ask about a good result: success, passing, working out.
_FAVORABLE_OUTCOME = re.compile(
    r"(?<![\w'’ʼ])(?:"
    r"успіх\w*|успішн\w*|вдаст\w*|вдал\w*|зда(?:м|си|сть|мо|сте|дуть)|"
    r"вийд\w*|вигра\w*|пройд\w*|"
    r"succeed(?:s|ed|ing)?|success(?:ful)?|pass(?:es|ed|ing)?|win(?:s|ning)?"
    r")(?![\w'’ʼ])",
    re.IGNORECASE,
)
# A cue flips the outcome across ordinary subjects and auxiliaries:
# «не він провалиться», «не буде в нього провалу», "won't he fail".
# A cue in an earlier clause, or behind a content word, does not.
_CLAUSE_BREAK = re.compile(r"[,;:.!?…]|\b(?:і|й|та|and|or)\b", re.IGNORECASE)
_NEGATION_WORD = re.compile(
    r"^(?:не|not|no|cannot|уникн\w*|уника\w*|avoid(?:s|ed|ing)?)$",
    re.IGNORECASE,
)
# «без провалу» / "without her failing" negate the outcome. A circumstance such as
# «без нього провалиться» or «без нього може провалитися» does not.
_ABSENCE_CUE = re.compile(r"^(?:без|without)$", re.IGNORECASE)
_FINITE_AUX = re.compile(
    r"^(?:"
    r"буде|будеш|будемо|будете|будуть|буду|"
    r"матиме|матиму|матимеш|матимемо|матимете|матимуть|"
    r"був|була|було|були|може|можуть|"
    r"will|would|do|does|did|is|are|am|was|were|"
    r"can|could|should|have|has|had"
    r")$",
    re.IGNORECASE,
)
_ABSENCE_PRONOUN = re.compile(
    r"^(?:"
    r"він|вона|воно|вони|я|ти|ми|ви|мене|мені|тебе|тобі|"
    r"нього|неї|них|нас|вас|нам|вам|його|її|їх|"
    r"he|she|it|they|we|you|i|him|her|them|me|us|"
    r"his|hers|their|our|your|my"
    r")$",
    re.IGNORECASE,
)
_ABSENCE_SUBJECT = re.compile(
    r"^(?:він|вона|воно|вони|я|ти|ми|ви|he|she|it|they|we|you|i)$",
    re.IGNORECASE,
)
# Nouns, adjectives, and gerunds after a pronoun are complements:
# «без її успіху», «без її провального», "without her win".
# Any other matched outcome is a verb circumstance: «без нього виграватиме».
_OUTCOME_COMPLEMENT = re.compile(
    r"^(?:"
    r".+ing|"
    r"провал(?:у|ом|і|а|ів|ам|ами|ах)?|провальн\w*|"
    r"невдач\w*|невдал\w*|програш\w*|програн\w*|"
    r"успіх\w*|успішн\w*|виграш\w*|вдал\w*|"
    r"failure|loss(?:es)?|success(?:ful)?|unsuccessful|"
    r"win|wins|flop|flops|pass|passes"
    r")$",
    re.IGNORECASE,
)
_VDAL_VERB = re.compile(
    r"^вдал(?:ося|ось|ась|ася|ися|ись|и)$",
    re.IGNORECASE,
)
_AMBIGUOUS_OUTCOME = re.compile(
    r"^(?:win|wins|flop|flops|pass|passes)$",
    re.IGNORECASE,
)


def _is_outcome_complement(outcome: str) -> bool:
    if _VDAL_VERB.fullmatch(outcome):
        return False
    return _OUTCOME_COMPLEMENT.fullmatch(outcome) is not None


_NEGATION_FILLER = re.compile(
    r"^(?:"
    r"він|вона|воно|вони|я|ти|ми|ви|мене|мені|мною|тебе|тобі|"
    r"нього|неї|них|нас|вас|нам|вам|"
    r"його|її|їх|мій|моя|моє|мої|твій|наш|ваш|"
    r"в|у|на|до|з|із|зі|для|про|"
    r"буде|будеш|будемо|будете|будуть|буду|"
    r"матиме|матиму|матимеш|матимемо|матимете|матимуть|"
    r"може|можуть|"
    r"he|she|it|they|we|you|i|him|her|them|me|us|"
    r"his|hers|their|our|your|my|"
    r"a|an|the|any|be|been|being|will|would|do|does|did|"
    r"have|has|had|is|are|am|can|could|should|there"
    r")$",
    re.IGNORECASE,
)
_NEGATION_FILLER_LIMIT = 6


def _is_negation_cue(word: str) -> bool:
    folded = word.casefold()
    return bool(
        _NEGATION_WORD.fullmatch(folded) or folded.endswith(("n't", "n’t", "nʼt"))
    )


def _negated_nearby(prefix: str, outcome: str) -> bool:
    clause = _CLAUSE_BREAK.split(prefix)[-1]
    words = re.findall(r"[\w'’ʼ]+", clause)
    skipped = 0
    skipped_finite = False
    skipped_pronoun = False
    skipped_subject = False
    for word in reversed(words):
        if _ABSENCE_CUE.fullmatch(word):
            if skipped_finite:
                return False
            if skipped_pronoun:
                if not _is_outcome_complement(outcome):
                    return False
                if skipped_subject and _AMBIGUOUS_OUTCOME.fullmatch(outcome):
                    return False
            return True
        if _is_negation_cue(word):
            return True
        if skipped >= _NEGATION_FILLER_LIMIT or _NEGATION_FILLER.fullmatch(word) is None:
            return False
        if _FINITE_AUX.fullmatch(word):
            skipped_finite = True
        if _ABSENCE_PRONOUN.fullmatch(word):
            skipped_pronoun = True
        if _ABSENCE_SUBJECT.fullmatch(word):
            skipped_subject = True
        skipped += 1
    return False


def _outcome_hit(pattern: re.Pattern[str], text: str) -> bool | None:
    """True when the stem is present, False when a nearby cue negates it."""
    match = pattern.search(text)
    if match is None:
        return None
    return not _negated_nearby(text[: match.start()], match.group(0))


def yes_no_polarity(text: str) -> YesNoPolarity:
    """Read whether a yes/no question asks about a good result or a bad one.

    «чи він провалиться чи ні» is unfavorable; «чи він матиме успіх» and
    «чи здам я іспит» are favorable. «чи не провалиться» and «чи не буде провалу»
    flip to favorable. «чи запуститься програма» stays neutral.
    A question with both or neither stays neutral.
    """
    cleaned = text or ""
    unfavorable = _outcome_hit(_UNFAVORABLE_OUTCOME, cleaned)
    favorable = _outcome_hit(_FAVORABLE_OUTCOME, cleaned)
    if unfavorable is True and favorable is not True:
        return YesNoPolarity.UNFAVORABLE
    if favorable is True and unfavorable is not True:
        return YesNoPolarity.FAVORABLE
    if unfavorable is False and favorable is not True:
        return YesNoPolarity.FAVORABLE
    if favorable is False and unfavorable is not True:
        return YesNoPolarity.UNFAVORABLE
    return YesNoPolarity.NEUTRAL


def is_collective_question(text: str) -> bool:
    """A question about a place or a group, not about the asker or the listener.

    «що очікувати наступного тижня в Україні», «що чекає світ», «що буде для нас»
    are collective; «що чекає мене на роботі» is personal.
    """
    cleaned = text or ""
    if _PERSONAL.search(cleaned):
        return False
    return bool(_PLACE.search(cleaned) or _GROUP.search(cleaned))


# A preposition or article right before a group cue: «у світі», «для нас», "in the world".
_SUBJECT_LEAD_IN = re.compile(
    r"(?:^|(?<=\s))((?:[ВвУу]|у|для|про|in|In|for|about|the)\s+)$"
)
# A carried subject that already names the place or group with its lead-in.
_SUBJECT_HAS_LEAD_IN = re.compile(
    r"^(?:[ВвУу]|у|для|про|in|for|about|the)\b",
    re.IGNORECASE,
)


def collective_subject(text: str) -> str | None:
    """The place or group phrase that made ``text`` collective, if any.

    «що очікувати наступного тижня в Україні» → «в Україні»;
    «що чекає у світі» → «у світі»; «що чекає світ» → «світ».
    """
    cleaned = text or ""
    if not is_collective_question(cleaned):
        return None
    place = _PLACE.search(cleaned)
    if place is not None:
        return place.group(0)
    group = _GROUP.search(cleaned)
    if group is None:
        return None
    lead = _SUBJECT_LEAD_IN.search(cleaned[: group.start()])
    if lead is not None:
        return f"{lead.group(1)}{group.group(0)}"
    return group.group(0)


def continue_follow_up_question(
    asked: TarotQuestion | None,
    previous: TarotQuestion | None,
) -> TarotQuestion | None:
    """A follow-up that names no new subject keeps the previous collective one.

    «що буде далі» after a spread about Ukraine becomes «що буде далі в Україні»,
    so the new reading stays impersonal. A follow-up that names a person or a
    new place keeps its own subject. A bare noun subject («світ») falls back to
    the previous question, which already reads as a full sentence.
    """
    if asked is None or previous is None or not previous.collective:
        return asked
    if asked.collective or _PERSONAL.search(asked.text):
        return asked
    subject = collective_subject(previous.text)
    if subject is None:
        return TarotQuestion(text=previous.text, yes_no=asked.yes_no)
    if subject.casefold() in asked.text.casefold():
        return asked
    if _SUBJECT_HAS_LEAD_IN.match(subject) is None:
        return TarotQuestion(text=previous.text, yes_no=asked.yes_no)
    carried = _short_question(f"{asked.text} {subject}")
    if not is_collective_question(carried):
        return TarotQuestion(text=previous.text, yes_no=asked.yes_no)
    return TarotQuestion(text=carried, yes_no=asked.yes_no)


@dataclass(frozen=True, slots=True)
class AnalysisCard:
    """One dealt card as the analysis model sees it."""

    position: str
    title: str
    reversed: bool
    meaning: str
    arcana: str


@dataclass(frozen=True, slots=True)
class TarotAnalysisInput:
    """Everything «Аналіз Юко» may read: the deal, the question, and the template reading."""

    language: str
    cards: tuple[AnalysisCard, ...]
    question: TarotQuestion | None
    together: str
    answer: str
    # The outcome card's next step, shown in «Разом» or the answer line.
    step: str = ""


@dataclass(frozen=True, slots=True)
class _Token:
    text: str
    start: int
    end: int

    @property
    def lower(self) -> str:
        return self.text.lower()

    @property
    def is_word(self) -> bool:
        return self.text[:1].isalnum() or self.text[:1] == "_"

    @property
    def is_quote(self) -> bool:
        return self.text in _QUOTE_MARKS


@dataclass(frozen=True, slots=True)
class _DealSpan:
    """Token indices of the tarot noun plus the request word next to it."""

    start: int
    end: int

    def __contains__(self, index: int) -> bool:
        return self.start <= index <= self.end


@dataclass(frozen=True, slots=True)
class DealtCard:
    key: str
    reversed: bool


@dataclass(frozen=True, slots=True)
class DealtSpread:
    """A spread as it was dealt and stored: cards in slot order, the question, the language."""

    cards: tuple[DealtCard, ...]
    question: TarotQuestion | None
    language: str

    @property
    def keys(self) -> tuple[str, ...]:
        return tuple(card.key for card in self.cards)


@dataclass(frozen=True, slots=True)
class TarotSpreadPrompt:
    """Buttons bound to one dealt spread message."""

    action_id: str


def _clean_ask(text: str) -> str:
    cleaned = _BOT_NOISE.sub(" ", text or "")
    cleaned = _POLITENESS.sub(" ", cleaned)
    return " ".join(cleaned.split()).strip()


def _tokens(text: str) -> list[_Token]:
    return [_Token(m.group(0), m.start(), m.end()) for m in _TOKEN.finditer(text)]


def _within_one_edit(left: str, right: str) -> bool:
    """True when ``left`` equals ``right`` or is one insert, delete, or swap away."""
    if left == right:
        return True
    if abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        return sum(a != b for a, b in zip(left, right)) == 1
    shorter, longer = (left, right) if len(left) < len(right) else (right, left)
    index = other = skipped = 0
    while index < len(shorter) and other < len(longer):
        if shorter[index] == longer[other]:
            index += 1
            other += 1
            continue
        skipped += 1
        if skipped > 1:
            return False
        other += 1
    return True


def _fuzzy_spread_cue(word: str) -> bool:
    if len(word) < _FUZZY_DEAL_MIN_LEN:
        return False
    return any(_within_one_edit(word, form) for form in _FUZZY_DEAL_FORMS)


def _is_deal_word(tokens: Sequence[_Token], index: int) -> bool:
    word = tokens[index].lower
    if _SPREAD_CUE.fullmatch(word) or _REQUEST_WORD.fullmatch(word) or _fuzzy_spread_cue(word):
        return True
    return word in _TIME_WORDS and index > 0 and tokens[index - 1].lower in _TIME_LEADS


def _reach_deal_word(tokens: Sequence[_Token], origin: int, step: int) -> int | None:
    """Index of the request word next to ``origin``, past at most a few fillers."""
    fillers = 0
    index = origin + step
    while 0 <= index < len(tokens):
        token = tokens[index]
        if token.is_quote:
            index += step
            continue
        if not token.is_word:
            return None
        if _is_deal_word(tokens, index):
            return index
        if fillers >= _MAX_DEAL_FILLERS or not _DEAL_FILLER.fullmatch(token.lower):
            return None
        fillers += 1
        index += step
    return None


def _lore_before(text: str, tokens: Sequence[_Token], start: int) -> bool:
    """«що таке», «історія», «чому» earlier in the same clause make it a lore question."""
    clause_start = 0
    for index in range(start - 1, -1, -1):
        token = tokens[index]
        if not token.is_word and not token.is_quote:
            clause_start = token.end
            break
    return bool(_TAROT_LORE.search(text[clause_start : tokens[start].start]))


def _is_negated(tokens: Sequence[_Token], index: int) -> bool:
    """«не розкидай», «не треба розкидати», "don't draw", "do not deal"."""
    before = index - 1
    if before >= 0 and tokens[before].lower in _NEGATED_MODALS:
        before -= 1
    return before >= 0 and tokens[before].lower in _NEGATIONS


def _tarot_deal_span(text: str, tokens: Sequence[_Token]) -> _DealSpan | None:
    for index, token in enumerate(tokens):
        if not token.is_word or not _TAROT_WORD.fullmatch(token.lower):
            continue
        left = _reach_deal_word(tokens, index, -1)
        right = _reach_deal_word(tokens, index, 1)
        if left is None and right is None:
            continue
        if any(deal is not None and _is_negated(tokens, deal) for deal in (left, right)):
            continue
        span = _DealSpan(
            start=index if left is None else left,
            end=index if right is None else right,
        )
        if _lore_before(text, tokens, span.start):
            continue
        return span
    return None


def _is_daily_ask(cleaned: str) -> bool:
    match = _DAILY_CARD.search(cleaned)
    if match is None or _TAROT_LORE.search(cleaned[: match.start()]):
        return False
    tokens = _tokens(cleaned)
    first = next(index for index, token in enumerate(tokens) if token.start == match.start())
    last = max(index for index, token in enumerate(tokens) if token.end <= match.end())
    return not _daily_card_negated(tokens, first, last)


def _daily_card_negated(tokens: Sequence[_Token], first: int, last: int) -> bool:
    """«не тягни карту дня», «не треба мені карту дня», «карту дня не тягни».

    The verb before the phrase may be any form («витягуй», «тягнути»), so the
    negation may sit before the phrase or one word before it.
    """
    head = _skip_fillers_left(tokens, first)
    verb = head - 1
    if _is_negated(tokens, head) or (verb >= 0 and tokens[verb].is_word and _is_negated(tokens, verb)):
        return True
    return last + 1 < len(tokens) and tokens[last + 1].lower in _NEGATIONS


def _skip_fillers_left(tokens: Sequence[_Token], index: int) -> int:
    for _ in range(_MAX_DEAL_FILLERS):
        before = index - 1
        if before < 0 or not tokens[before].is_word:
            break
        if not _DEAL_FILLER.fullmatch(tokens[before].lower):
            break
        index = before
    return index


def parse_tarot_spread_ask(text: str) -> TarotSpreadAsk | None:
    """Detect a deal/spread ask. Catalog menus and poll asks stay out.

    A tarot noun deals only with a request word next to it («розкинь таро»,
    «таро на тиждень»): a few fillers may sit between, a comma may not.
    """
    raw = (text or "").strip()
    if _TARO_COMMAND.match(raw):
        if _TARO_DAILY_ARG.match(raw):
            return TarotSpreadAsk(count=ONE_CARD_COUNT, raw_text=raw, daily=True)
        return TarotSpreadAsk(count=THREE_CARD_COUNT, raw_text=raw, odds=asks_for_odds(raw))
    cleaned = _clean_ask(text)
    if not cleaned:
        return None
    if _POLL_NOISE.search(cleaned) or _MENU_NOISE.search(cleaned):
        return None
    if _is_daily_ask(cleaned):
        return TarotSpreadAsk(count=ONE_CARD_COUNT, raw_text=cleaned, daily=True)
    tokens = _tokens(cleaned)
    if _tarot_deal_span(cleaned, tokens) is None and not _asks_to_deal_cards(cleaned, tokens):
        return None
    return _spread_ask(cleaned)


def _asks_to_deal_cards(cleaned: str, tokens: Sequence[_Token]) -> bool:
    """«розкинь карти», but not «не розкидай карти»."""
    verb_at = {token.start: index for index, token in enumerate(tokens)}
    return any(
        not _is_negated(tokens, verb_at[match.start()]) if match.start() in verb_at else True
        for match in _CARD_DEAL.finditer(cleaned)
    )


def parse_tarot_follow_up_deal(text: str) -> TarotSpreadAsk | None:
    """A bare imperative deal verb with no tarot noun («а тепер розкидай», "deal again").

    It means a deal only in a chat that was just dealt a spread: the caller checks
    ``FOLLOW_UP_DEAL_WINDOW`` and tries ``parse_tarot_spread_ask`` first.
    """
    cleaned = _clean_ask(text)
    if not cleaned or _POLL_NOISE.search(cleaned) or _MENU_NOISE.search(cleaned):
        return None
    if _FOLLOW_UP_DEAL_AGAIN.search(cleaned):
        return _spread_ask(cleaned)
    tokens = _tokens(cleaned)
    if any(_deal_verb_stands_alone(tokens, index) for index in _redeal_verbs(cleaned, tokens)):
        return _spread_ask(cleaned)
    return None


def _redeal_verbs(cleaned: str, tokens: Sequence[_Token]) -> list[int]:
    """Indexes of imperative re-deal verbs that are neither negated nor inside a lore question."""
    found = []
    for index, token in enumerate(tokens):
        if not token.is_word or token.lower not in _FOLLOW_UP_DEAL_FORMS:
            continue
        if _is_negated(tokens, index):
            continue
        if _lore_before(cleaned, tokens, index):
            continue
        found.append(index)
    return found


def _asks_to_redeal(cleaned: str) -> bool:
    return bool(_FOLLOW_UP_DEAL_AGAIN.search(cleaned) or _redeal_verbs(cleaned, _tokens(cleaned)))


def _deal_verb_stands_alone(tokens: Sequence[_Token], index: int) -> bool:
    """«розкидай по вірогідностям», «розкинь ще», «розкидай, що буде» — not «розкидай картинки»."""
    if index + 1 >= len(tokens):
        return True
    following = tokens[index + 1]
    if not following.is_word:
        return True
    word = following.lower
    if word.startswith(("карт", "card")):
        return re.fullmatch(_CARD_NOUN, word) is not None
    return bool(
        _DEAL_FILLER.fullmatch(word)
        or _QUESTION_WORD.fullmatch(word)
        or word in _TIME_WORDS
        or word in _FOLLOW_UP_FILLERS
    )


def _spread_ask(cleaned: str) -> TarotSpreadAsk:
    count = ONE_CARD_COUNT if _ONE_CARD.search(cleaned) else THREE_CARD_COUNT
    return TarotSpreadAsk(
        count=count,
        raw_text=cleaned,
        odds=asks_for_odds(cleaned),
        redeal=_asks_to_redeal(cleaned),
    )


def _question_kind(tokens: Sequence[_Token], index: int, span: _DealSpan | None) -> bool | None:
    """``True`` for a yes/no lead, ``False`` for an open one, ``None`` when not a question word."""
    word = tokens[index].lower
    if _QUESTION_WORD.fullmatch(word):
        return word in _YES_NO_WORDS
    if not _YES_NO_AUX.fullmatch(word):
        return None
    at_clause_start = index == 0 or not tokens[index - 1].is_word or (
        span is not None and index - 1 in span
    )
    return True if at_clause_start else None


def _question_end(text: str, tokens: Sequence[_Token], start: int, span: _DealSpan | None) -> int:
    for index in range(start + 1, len(tokens)):
        token = tokens[index]
        if token.text in _SENTENCE_END:
            return token.start
        if span is not None and index == span.start:
            return token.start
    return len(text)


def _short_question(text: str) -> str:
    topic = text.strip(" \t,;:—–-?!.«»\"“”")
    if len(topic) <= QUESTION_MAX_CHARS:
        return topic
    cut = topic[:QUESTION_MAX_CHARS].rsplit(" ", 1)[0].rstrip(" ,;:—–-")
    return f"{cut}…"


def _question_at(cleaned: str, tokens: Sequence[_Token], span: _DealSpan | None) -> TarotQuestion | None:
    for index, token in enumerate(tokens):
        if not token.is_word or (span is not None and index in span):
            continue
        kind = _question_kind(tokens, index, span)
        if kind is None:
            continue
        topic = _short_question(cleaned[token.start : _question_end(cleaned, tokens, index, span)])
        if len(topic.split()) >= 2:
            return TarotQuestion(text=topic, yes_no=kind)
    return None


def _question_marked(cleaned: str, tokens: Sequence[_Token], span: _DealSpan | None) -> TarotQuestion | None:
    """A clause that ends in «?» without a question word («я здам іспит?») is yes/no."""
    first: int | None = None
    for index, token in enumerate(tokens):
        if token.text in _SENTENCE_END:
            if token.text == "?" and first is not None:
                topic = _short_question(cleaned[tokens[first].start : token.start])
                if len(topic.split()) >= 2:
                    return TarotQuestion(text=topic, yes_no=True)
            first = None
            continue
        if first is None and token.is_word and (span is None or index not in span):
            first = index
        elif first is not None and span is not None and index in span:
            first = None
    return None


def tarot_question(text: str) -> TarotQuestion | None:
    """The question inside a tarot ask («розкинь таро що чекає завтра»), if any."""
    cleaned = _clean_ask(_TARO_COMMAND.sub(" ", (text or "").strip(), count=1))
    if not cleaned:
        return None
    tokens = _tokens(cleaned)
    span = _tarot_deal_span(cleaned, tokens)
    return _question_at(cleaned, tokens, span) or _question_marked(cleaned, tokens, span)


def looks_like_tarot_spread(text: str) -> bool:
    return parse_tarot_spread_ask(text) is not None


def normalize_seed(text: str) -> str:
    return " ".join((text or "").split()).strip()


def spread_question(
    *,
    ask_text: str,
    reply_text: str = "",
    reply_to_message_id: int | None = None,
    reply_to_bot: bool = False,
) -> str:
    """The text a spread reads: the replied-to message for a reply, otherwise the ask.

    A reply to the bot's own message reads the ask: that message is an earlier
    answer, not the question the asker wants the cards to read.
    """
    if reply_to_message_id is not None and not reply_to_bot:
        replied = normalize_seed(reply_text)
        if replied:
            return replied
    return normalize_seed(ask_text)


def spread_seed(
    *,
    chat_id: int,
    message_id: int | None,
    ask_text: str,
    reply_text: str = "",
    reply_to_message_id: int | None = None,
    reply_to_bot: bool = False,
) -> str:
    """Key one deal to the asking message, so a repeated ask deals a new spread.

    Telegram message ids are unique per chat, so ``chat_id:message_id`` names one
    request. Without a message id (synthetic turns) only the question is hashed.
    """
    question = spread_question(
        ask_text=ask_text,
        reply_text=reply_text,
        reply_to_message_id=reply_to_message_id,
        reply_to_bot=reply_to_bot,
    )
    if message_id is None:
        return question
    return f"{chat_id}:{message_id}|{question}"


def daily_seed(*, user_id: int, day: date) -> str:
    """One card per person per calendar day, whatever the ask says."""
    return f"daily:{user_id}:{day.isoformat()}"


def deal_from_seed(
    seed: str,
    keys: Sequence[str],
    *,
    count: int,
) -> tuple[DealtCard, ...]:
    """Same seed and deck order always deal the same cards and orientations."""
    if count < 1:
        raise ValueError("spread count must be at least 1")
    deck = list(keys)
    if count > len(deck):
        raise ValueError("spread count exceeds the deck")
    digest = hashlib.sha256(normalize_seed(seed).encode("utf-8")).digest()
    rng = random.Random(int.from_bytes(digest, "big"))
    rng.shuffle(deck)
    dealt: list[DealtCard] = []
    for key in deck[:count]:
        dealt.append(DealtCard(key=key, reversed=bool(rng.randrange(2))))
    return tuple(dealt)
