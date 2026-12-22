"""Match reply length to the ask.

A short question or reaction is a request for a brief take. A real request
can still get a fuller answer. Domain only — no I/O.
"""

from __future__ import annotations

import re
from enum import Enum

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
    r"look\s+up|google|search|recommend|порадь|рекоменд\w*"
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
    r"варто\s+зазначити|it\s+is\s+worth\s+noting)",
    re.IGNORECASE,
)

BRIEF_MAX_SENTENCES = 2
BRIEF_MAX_CHARS = 280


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


class ReplyLengthPolicy:
    """Classify the ask, write the prompt hint, and fit a lecture down."""

    def classify(self, text: str) -> ReplyLength:
        body = ask_body(text)
        if not body:
            return ReplyLength.OPEN
        if _FULL_ASK.search(body) or _DIRECTED_ASK.search(body):
            return ReplyLength.OPEN
        words = body.rstrip("?").split()
        if _BRIEF_CUE.search(body) and len(words) <= 8:
            return ReplyLength.BRIEF
        if _SHORT_QUESTION.search(body) and len(words) <= 6:
            return ReplyLength.BRIEF
        if body.endswith("?") and len(words) <= 4:
            return ReplyLength.BRIEF
        return ReplyLength.OPEN

    def instruction(self, length: ReplyLength) -> str:
        if length is ReplyLength.BRIEF:
            return (
                "The latest message is a short question or reaction. "
                "Reply with a brief take in one or two short sentences. "
                "Keep the useful fact. Do not lecture. "
                "Do not add topic switches, process talk, or extra caveats. "
                "Stay on the asked topic; do not pivot to anime, Steam, or the café menu unless they asked."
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
        kept = [
            sentence
            for sentence in sentences
            if not self._is_padding(sentence, ask=ask, remaining=len(sentences))
        ]
        if not kept:
            kept = [sentences[0]]
        if len(kept) > BRIEF_MAX_SENTENCES:
            kept = kept[:BRIEF_MAX_SENTENCES]
        fitted = " ".join(kept).strip()
        if len(fitted) > BRIEF_MAX_CHARS and kept:
            first = kept[0]
            if len(first) <= BRIEF_MAX_CHARS:
                fitted = first
        return fitted or text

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
        return False
