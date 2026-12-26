"""Match reply length to the ask and to the room.

A short question or reaction is a request for a brief take. In a group, ordinary
chat stays brief too: a short answer, a light joke or flirt when it fits, then
stop. A real request can still get a fuller answer. Domain only — no I/O.
"""

from __future__ import annotations

import re
from enum import Enum

from yuko.domain.character_menu import looks_like_unnamed_character_menu_ask

_BOT_NAME = re.compile(
    r"@?\b(?:yuko|юко|yoko|youko|юка|йоко)(?:_bot)?\b",
    re.IGNORECASE,
)

# Asks that want more than a take: explain, search, look up, recommend.
_FULL_ASK = re.compile(
    r"(?:"
    r"розкаж\w*|поясн\w*|детальн\w*|докладн\w*|опиш\w*|"
    r"більше\s+(?:про|деталей)|що\s+таке|що\s+за|що\s+це\s+за|"
    r"хто\s+так\w*|погугл\w*|загугл\w*|пошукай|знайди|"
    r"explain|details?|tell\s+me(?:\s+about)?|what\s+is|who\s+is|"
    r"look\s+up|google|search|^find\b|recommend|порадь|рекоменд\w*"
    r")",
    re.IGNORECASE,
)

# Directed café asks stay a real request even when the line is short.
_DIRECTED_ASK = re.compile(
    r"\b(?:"
    r"новини|news|latest|меню|постер|фото|steam|стім|"
    r"рекоменд\w*|порадь|recommend"
    r")\b",
    re.IGNORECASE,
)

# Vague follow-ups and short reactions. «чого так» is the live group case.
_BRIEF_CUE = re.compile(
    r"(?:"
    r"чого\s+так|чому\s+так|як\s+так|чого\s+це|чому\s+це|"
    r"ну\s+і\s+що|і\s+що|серйозно|жесть|"
    r"why(?:\s+so)?|how\s+come|really|"
    r"^(?:ок|ага|ясно|вау|лол|хм+|wow|lol|hm+)\b"
    r")",
    re.IGNORECASE,
)

_SHORT_QUESTION = re.compile(
    r"^(?:чому|чого|навіщо|як|що|why|how|what)\b",
    re.IGNORECASE,
)

_SENTENCE = re.compile(r"[^.!?…]+(?:[.!?…]+|$)", re.DOTALL)

_HOSTING_PIVOT = re.compile(
    r"(?:"
    r"можемо\s+(?:ще\s+)?(?:поговорити|обговорити)|"
    r"поговоримо\s+про|"
    r"якщо\s+хочеш.+(?:аніме|anime|steam|стім|меню)|"
    r"we\s+can\s+(?:also\s+)?talk|"
    r"want\s+to\s+talk\s+about"
    r")",
    re.IGNORECASE,
)

_CAFE_TOPIC = re.compile(
    r"\b(?:аніме|anime|steam|стім|меню|кав[аиу]|coffee)\b",
    re.IGNORECASE,
)

_PROCESS = re.compile(
    r"^(?:коротко|in\s+short|to\s+summarize|let\s+me\s+explain|"
    r"зараз\s+поясню|давай\s+по\s+пунктах|спочатку)\b",
    re.IGNORECASE,
)

_CAVEAT = re.compile(
    r"(?:я\s+не\s+юрист|i\s+am\s+not\s+a\s+lawyer|"
    r"це\s+лише\s+моя\s+думка|звісно,?\s+це\s+складна\s+тема|"
    r"варто\s+зазначити|варто\s+пам['’]?ятати|важливо\s+розуміти|"
    r"it\s+is\s+worth\s+noting)",
    re.IGNORECASE,
)

# Room jokes and teases. Answer the tone; do not switch into a lecture.
_JOKE_ASK = re.compile(
    r"(?:"
    r"[😂🤣😅😆]|"
    r"серйозн\w*\s+реч|"
    r"зануд|"
    r"інколи\s+виклик|"
    r"just\s+kidding|jk\b"
    r")",
    re.IGNORECASE,
)

_PREACH = re.compile(
    r"(?:"
    r"законопро[єе]кт|штраф|заборон|кримінальн|"
    r"юридичн|з\s+точки\s+зору\s+закону|"
    r"відповідальн\w*\s+за|"
    r"судов\w*\s+наук|псевдонаук|"
    r"bill|statute|legal(?:ly)?"
    r")",
    re.IGNORECASE,
)

_APOLOGY = re.compile(
    r"(?:"
    r"вибач\w*|пробач\w*|перепрош\w*|мені\s+шкода|"
    r"sorry|i\s+apologi[sz]e|my\s+bad"
    r")",
    re.IGNORECASE,
)

_PROMISE = re.compile(
    r"(?:"
    r"обіцяю|більше\s+не\s+(?:буду|вигадуватиму|вигадую)|"
    r"i\s+promise|won'?t\s+(?:invent|make\s+that\s+up)|"
    r"will\s+not\s+(?:invent|make\s+that\s+up)"
    r")",
    re.IGNORECASE,
)

BRIEF_MAX_SENTENCES = 2
BRIEF_MAX_CHARS = 280
_ELLIPSIS = "…"
_TRAILING_PUNCT = ".,;:—-"
_GROUP_TYPES = frozenset({"group", "supergroup"})


class ReplyLength(Enum):
    BRIEF = "brief"
    OPEN = "open"


def ask_body(text: str) -> str:
    """User text without the bot name or extra space."""
    cleaned = _BOT_NAME.sub(" ", text or "")
    return " ".join(cleaned.split()).strip()


def split_sentences(text: str) -> list[str]:
    chunks: list[str] = []
    for para in re.split(r"\n+", (text or "").strip()):
        para = para.strip()
        if not para:
            continue
        found = _SENTENCE.findall(para)
        chunks.extend(piece.strip() for piece in found if piece.strip())
    return chunks


def is_group_chat(chat_type: str | None) -> bool:
    return (chat_type or "").strip().lower() in _GROUP_TYPES


class ReplyLengthPolicy:
    """Classify the ask, write the prompt hint, and fit a lecture down."""

    def classify(
        self,
        text: str,
        *,
        chat_type: str | None = None,
        about_whole_message: bool = False,
    ) -> ReplyLength:
        """``about_whole_message``: a reply about a message with several parts
        (a dealt spread), so even «що думаєш?» needs room for all of them."""
        if about_whole_message:
            return ReplyLength.OPEN
        body = ask_body(text)
        if not body:
            return ReplyLength.OPEN
        if _FULL_ASK.search(body):
            return ReplyLength.OPEN
        # A character menu is a real request: keep every listed name, even in a group.
        if looks_like_unnamed_character_menu_ask(text):
            return ReplyLength.OPEN
        # Groups stay short unless the person asked for a real explanation.
        # Mentioning Steam or news is not a license for a lecture.
        if is_group_chat(chat_type):
            return ReplyLength.BRIEF
        if _DIRECTED_ASK.search(body):
            return ReplyLength.OPEN
        if self.is_short_reaction(text):
            return ReplyLength.BRIEF
        return ReplyLength.OPEN

    def is_short_reaction(self, text: str) -> bool:
        """True for a bare short question or reaction such as «чого так»."""
        body = ask_body(text)
        if not body or _FULL_ASK.search(body) or _DIRECTED_ASK.search(body):
            return False
        words = body.rstrip("?").split()
        if _BRIEF_CUE.search(body) and len(words) <= 8:
            return True
        if _SHORT_QUESTION.search(body) and len(words) <= 6:
            return True
        if body.endswith("?") and len(words) <= 4:
            return True
        return False

    def is_joke_ask(self, text: str) -> bool:
        """True when the line is a tease or a laugh, not a request to explain."""
        body = ask_body(text)
        return bool(body) and _JOKE_ASK.search(body) is not None

    def instruction(self, length: ReplyLength) -> str:
        if length is ReplyLength.BRIEF:
            return (
                "The latest message wants a brief take. "
                "Reply with a brief take in one or two short sentences: "
                "answer, then a light joke or light flirt when it fits, then stop. "
                "Keep the useful fact. Do not lecture. "
                "Match the room: if they joke or tease, answer that tone "
                "with a light joke, not a legal or moral lecture. "
                "Do not add topic switches, process talk, extra caveats, "
                "stacked apologies, or extra promises. "
                "If you misread a word, correct it in one short line. "
                "Stay on the asked topic; do not pivot to anime, Steam, or the café menu unless they asked. "
                "Do not invent news, votes, awards, or other facts."
            )
        return (
            "This is a real request. A fuller answer is fine when the question needs it. "
            "Stay on topic and do not pad with unrelated asides."
        )

    def fit(self, reply: str, *, ask: str, length: ReplyLength) -> str:
        """Keep a brief ask brief. Leave a real request's reply unchanged."""
        text = (reply or "").strip()
        if not text or length is not ReplyLength.BRIEF:
            return reply
        sentences = split_sentences(text)
        if not sentences:
            return text
        kept = [sentences[0]]
        kept.extend(
            sentence
            for sentence in sentences[1:]
            if not self._is_padding(sentence, ask=ask, remaining=len(sentences))
        )
        if self.is_joke_ask(ask):
            kept = self._drop_preachy(kept, ask=ask)
        kept = self._drop_stacked_apology(kept)
        if len(kept) > BRIEF_MAX_SENTENCES:
            kept = kept[:BRIEF_MAX_SENTENCES]
        fitted = " ".join(kept).strip()
        if len(fitted) > BRIEF_MAX_CHARS:
            fitted = self._clip(fitted, kept[0] if kept else fitted)
        return fitted or text

    def _drop_stacked_apology(self, sentences: list[str]) -> list[str]:
        useful = [
            sentence
            for sentence in sentences
            if not _APOLOGY.search(sentence) and not _PROMISE.search(sentence)
        ]
        if useful:
            return useful
        # One short apology is enough; drop the extra promises after it.
        first = sentences[0]
        return [first]

    def _clip(self, fitted: str, first: str) -> str:
        """Drop a later sentence when it still fits; otherwise hard-clip."""
        if len(first) <= BRIEF_MAX_CHARS:
            return first
        return self._hard_clip(first)

    def _hard_clip(self, text: str) -> str:
        """Cut at a word when possible and mark the cut with «…»."""
        budget = BRIEF_MAX_CHARS - len(_ELLIPSIS)
        clipped = self._clip_at_word(text, budget).rstrip(_TRAILING_PUNCT + " ")
        if not clipped:
            clipped = text[:budget].rstrip()
        return f"{clipped}{_ELLIPSIS}"

    @staticmethod
    def _clip_at_word(text: str, limit: int) -> str:
        if len(text) <= limit:
            return text
        window = text[:limit]
        cut_inside_word = (
            limit < len(text)
            and not window[-1].isspace()
            and not text[limit].isspace()
        )
        if cut_inside_word and any(char.isspace() for char in window):
            window = window.rsplit(None, 1)[0]
        return window.rstrip()

    def _is_padding(self, sentence: str, *, ask: str, remaining: int) -> bool:
        if remaining <= 1:
            return False
        if _HOSTING_PIVOT.search(sentence):
            return True
        if _PROCESS.search(sentence) or _CAVEAT.search(sentence):
            return True
        ask_lower = (ask or "").lower()
        if _CAFE_TOPIC.search(sentence) and not _CAFE_TOPIC.search(ask_lower):
            return True
        if self.is_joke_ask(ask) and _PREACH.search(sentence) and not _PREACH.search(ask):
            return True
        return False

    def _drop_preachy(self, sentences: list[str], *, ask: str) -> list[str]:
        useful = [
            sentence
            for sentence in sentences
            if not (_PREACH.search(sentence) and not _PREACH.search(ask or ""))
        ]
        return useful or sentences[:1]
