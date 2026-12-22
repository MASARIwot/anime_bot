"""Keep news, votes, and awards grounded in this turn's live results.

A reply may joke, but it must not present an unverified Steam item, vote, or
award as an official fact. Evidence is the live tool block from this turn,
not earlier chat. Domain only — no I/O.
"""

from __future__ import annotations

import re

_NEWS_CLAIM = re.compile(
    r"(?:"
    r"steam\s*awards|стім\s*awards|стим\s*awards|"
    r"нагороди?\s+(?:від\s+)?(?:steam|стім|стим)|"
    r"(?:steam|стім|стим)\s+нагород|"
    r"голосуван\w*|проголосув\w*|проголосувал\w*|"
    r"\bvotes?\b|\bvoted\b|\bvoting\b|"
    r"номін\w*|nominat\w*|"
    r"офіційн\w*.{0,48}(?:голос|нагород|результат|перемог|steam|стім)|"
    r"official(?:ly)?.{0,48}(?:vote|award|winner|nominat|steam)"
    r")",
    re.IGNORECASE | re.DOTALL,
)

_CLAIM_TOKEN = re.compile(
    r"(?:"
    r"steam\s*awards|стім\s*awards|стим\s*awards|"
    r"нагороди?\s+(?:від\s+)?(?:steam|стім|стим)|"
    r"(?:steam|стім|стим)\s+нагород|"
    r"голосуван\w*|проголосув\w*|"
    r"\bvotes?\b|\bvoted\b|\bvoting\b|"
    r"номін\w*|nominat\w*|"
    r"переміг\w*|winner"
    r")",
    re.IGNORECASE,
)

_EMPTY_EVIDENCE = re.compile(
    r"(?:"
    r"found no clear results|"
    r"returned nothing|"
    r"returned no posts|"
    r"could not find|"
    r"is unavailable|"
    r"нічого не дав|"
    r"не знайшов|"
    r"не знайшла|"
    r"порожня|"
    r"немає|"
    r"недоступн"
    r")",
    re.IGNORECASE,
)

_NOT_A_CLAIM = re.compile(
    r"(?:"
    r"не\s+(?:буду\s+)?(?:вигадувати|стверджувати)|"
    r"більше\s+не\s+(?:буду|вигадуватиму)|"
    r"will\s+not\s+(?:invent|claim|treat)|"
    r"won'?t\s+(?:invent|claim)|"
    r"do\s+not\s+invent"
    r")",
    re.IGNORECASE,
)

HONEST_MISS = {
    "uk": "У живих результатах цього немає, тож не буду це стверджувати.",
    "en": "Live results do not show that, so I will not treat it as fact.",
}

_QUERY_HEADER = re.compile(
    r"^\[(?:Live web results for:|Live Steam store data|Живі дані Steam).*$",
    re.IGNORECASE,
)
_INSTRUCTION_LINE = re.compile(
    r"(?:"
    r"^\[Answer only from|"
    r"do not invent|"
    r"не вигадуй|"
    r"use only these|"
    r"бери лише ці|"
    r"unverified claims"
    r")",
    re.IGNORECASE,
)


class NewsClaimPolicy:
    """Drop a news, vote, or award claim that live results did not support."""

    def claims_news(self, text: str) -> bool:
        blob = text or ""
        if not _NEWS_CLAIM.search(blob):
            return False
        # A promise or refusal to invent is not an official news claim.
        if _NOT_A_CLAIM.search(blob) and not re.search(
            r"(?:офіційн\w*|official(?:ly)?|виграв|won|winner)",
            blob,
            re.IGNORECASE,
        ):
            return False
        return True

    def evidence_body(self, evidence: str) -> str:
        """Live result lines only. The search query header is not a returned item."""
        kept: list[str] = []
        for raw in (evidence or "").splitlines():
            line = raw.strip()
            if not line or _QUERY_HEADER.search(line) or _INSTRUCTION_LINE.search(line):
                continue
            kept.append(line)
        return "\n".join(kept)

    def supported(self, reply: str, evidence: str) -> bool:
        blob = self.evidence_body(evidence)
        if not blob.strip():
            return False
        if _EMPTY_EVIDENCE.search(blob) and not _CLAIM_TOKEN.search(blob):
            return False
        tokens = [match.group(0).casefold() for match in _CLAIM_TOKEN.finditer(reply or "")]
        if not tokens:
            return True
        evidence_lower = blob.casefold()
        return any(token in evidence_lower for token in tokens)

    def fit(self, reply: str, *, evidence: str, language: str = "uk") -> str:
        text = (reply or "").strip()
        if not text or not self.claims_news(text):
            return reply
        if self.supported(text, evidence):
            return reply
        lang = "en" if (language or "").strip().lower() == "en" else "uk"
        return HONEST_MISS[lang]
