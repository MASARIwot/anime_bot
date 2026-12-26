"""A model reply about a dealt spread reads every dealt card, or it is not sent.

The turn asks the reply model, checks the text against the stored deal, asks
once more with the missing cards named, and otherwise sends the template
recap. Nothing here deals a card or calls a model. Pure, no I/O.
"""

from __future__ import annotations

from dataclasses import dataclass

from yuko.domain.tarot import DealtSpread
from yuko.services.tarot_guard import TarotCardMentions, contradicts_caption_verdict
from yuko.services.tarot_reader import TarotReader, plain_text


@dataclass(frozen=True, slots=True)
class SpreadCoverage:
    """How a reply covers a dealt spread: slot labels it left out, and any card from outside."""

    missing: tuple[str, ...] = ()
    other_cards: bool = False
    contradicts_verdict: bool = False

    @property
    def complete(self) -> bool:
        return not self.missing and not self.other_cards and not self.contradicts_verdict


class TarotFollowUpCover:
    def __init__(self, reader: TarotReader, mentions: TarotCardMentions) -> None:
        self._reader = reader
        self._mentions = mentions

    def coverage(self, text: str, spread: DealtSpread) -> SpreadCoverage:
        keys = spread.keys
        missing = set(self._mentions.missing(text, keys))
        labels = self._reader.labels(spread)
        answer = ""
        if spread.question is not None:
            answer = plain_text(
                self._reader.answer(spread.cards, spread.question, language=spread.language)
            )
        return SpreadCoverage(
            missing=tuple(label for key, label in zip(keys, labels) if key in missing),
            other_cards=self._mentions.names_other_card(text, keys),
            contradicts_verdict=contradicts_caption_verdict(text, answer),
        )

    def instruction(self, spread: DealtSpread) -> str:
        """The cue the first reply gets: every card it must read, and the question."""
        return (
            "[This reply is about the dealt spread above, so it may run longer than a usual group reply. "
            f"Read every card by its exact title, with its position and side: {self._cards(spread)}. "
            f"Then answer {self._question(spread)}. Name no other tarot card. "
            "If the spread already gave a yes/no verdict, keep that verdict; "
            "do not say the cards give no reliable yes or no.]"
        )

    def retry_note(self, spread: DealtSpread, coverage: SpreadCoverage) -> str:
        """The cue for the one retry: what the first reply got wrong."""
        problems: list[str] = []
        if coverage.missing:
            problems.append(f"it left out {'; '.join(coverage.missing)}")
        if coverage.other_cards:
            problems.append("it named a card that was not dealt")
        if coverage.contradicts_verdict:
            problems.append("it contradicted the spread's yes/no answer")
        return (
            f"[A draft of this reply was rejected: {' and '.join(problems)}. "
            f"Write it again. Name every dealt card by its exact title, with its position and side: "
            f"{self._cards(spread)}. Then answer {self._question(spread)}. Name no other tarot card. "
            "If the spread already gave a yes/no verdict, keep that verdict.]"
        )

    def recap(self, spread: DealtSpread) -> str:
        return self._reader.recap(spread)

    def _cards(self, spread: DealtSpread) -> str:
        return "; ".join(self._reader.labels(spread))

    @staticmethod
    def _question(spread: DealtSpread) -> str:
        if spread.question is None:
            return "what the spread says as a whole"
        return f"the original question «{spread.question.text}»"
