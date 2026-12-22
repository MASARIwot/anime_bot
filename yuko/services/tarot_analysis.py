"""«Аналіз Юко»: the opt-in model reading behind a three-card spread's button.

One model call on the first press, checked against the dealt cards, sent as a
reply to the spread, then cached in the spread's pending payload. Dealing a
spread never comes here.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterable
from functools import partial

from yuko.agents.tarot_analysis import TarotAnalyst
from yuko.data.tarot import TarotCard
from yuko.domain.tarot import TarotAnalysisInput
from yuko.domain.view import CallbackOutcome, CallbackReply
from yuko.domain.watch import PendingAction
from yuko.i18n import catalog
from yuko.repositories.messages import MessageRepository
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.services.tarot import TarotSpreadService

logger = logging.getLogger(__name__)

ANALYSIS_PAYLOAD_KEY = "analysis"
# Under Telegram's callback answer window, so the failure toast still shows.
DEFAULT_ANALYSIS_TIMEOUT_SECONDS = 12.0
ANALYSIS_MAX_CHARS = 2000

_APOSTROPHES = str.maketrans({"’": "'", "ʼ": "'"})
# Case endings a model may put on a Ukrainian title word («Королеву», «Тузом»).
_ENDINGS = (
    "ами|ями|ові|еві|ого|ому|ою|ею|єю|ом|ем|єм|ів|їв|ам|ям|ах|ях|им|ім|ій|ої|ий|их|"
    "а|я|у|ю|і|ї|е|є|о|и|ь|й|'s|s"
)
_SOFT_TAIL = "аяоеєьйіиїю"


def _word_pattern(word: str) -> str:
    stem = word[:-1] if len(word) > 3 and word[-1] in _SOFT_TAIL else word
    return f"{re.escape(stem)}(?:{_ENDINGS})?"


def _title_pattern(title: str) -> re.Pattern[str]:
    words = title.translate(_APOSTROPHES).split()
    if len(words) > 1 and words[0] == "The":
        words = words[1:]
    body = r"\s+".join(_word_pattern(word) for word in words)
    return re.compile(rf"(?<![\w']){body}(?![\w'])")


class TarotAnalysisGuard:
    """Reject a model reading that drops a dealt card or names a card outside the spread."""

    def __init__(self, cards: Iterable[TarotCard]) -> None:
        self._patterns: list[tuple[str, str, re.Pattern[str]]] = []
        self._keys_by_title: dict[str, str] = {}
        for card in cards:
            for title in (card.title_uk, card.title_en):
                self._patterns.append((card.key, title, _title_pattern(title)))
                self._keys_by_title[title] = card.key

    def accepts(self, text: str, reading: TarotAnalysisInput) -> bool:
        body = (text or "").translate(_APOSTROPHES).strip()
        if not body or len(body) > ANALYSIS_MAX_CHARS:
            return False
        dealt_keys = {self._keys_by_title.get(card.title) for card in reading.cards}
        dealt_titles = {card.title for card in reading.cards}
        masked = body
        for key, title, pattern in self._patterns:
            if title in dealt_titles and not pattern.search(body):
                return False
            if key in dealt_keys:
                masked = pattern.sub(" ", masked)
        return not any(
            pattern.search(masked) for key, _title, pattern in self._patterns if key not in dealt_keys
        )


class TarotAnalysisService:
    """Handle a «Аналіз Юко» press on a ``tarot_spread`` action."""

    def __init__(
        self,
        analyst: TarotAnalyst,
        *,
        spreads: TarotSpreadService,
        pending: PendingActionRepository,
        messages: MessageRepository,
        guard: TarotAnalysisGuard,
        timeout_seconds: float = DEFAULT_ANALYSIS_TIMEOUT_SECONDS,
    ) -> None:
        self._analyst = analyst
        self._spreads = spreads
        self._pending = pending
        self._messages = messages
        self._guard = guard
        self._timeout = timeout_seconds
        self._in_flight: set[str] = set()

    async def analyze(
        self,
        action: PendingAction,
        *,
        language: str,
        actor_id: int,
        message_id: int | None,
    ) -> CallbackOutcome:
        strings = catalog(language)
        if not self._spreads.bound_to(message_id, action.prompt_message_id):
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        if action.payload.get(ANALYSIS_PAYLOAD_KEY):
            return CallbackOutcome(toast=strings.TAROT_ANALYSIS_DONE)
        if action.id in self._in_flight:
            return CallbackOutcome(toast=strings.TAROT_ANALYSIS_BUSY)
        reading = self._spreads.analysis_input(action.payload)
        if reading is None:
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        self._in_flight.add(action.id)
        text = await self._generate(reading)
        if text is None:
            self._in_flight.discard(action.id)
            return CallbackOutcome(toast=strings.TAROT_ANALYSIS_FAILED)
        return CallbackOutcome(
            reply=CallbackReply(
                text=text,
                settle=partial(self._settle, action, text, actor_id, language),
            )
        )

    async def _generate(self, reading: TarotAnalysisInput) -> str | None:
        try:
            async with asyncio.timeout(self._timeout):
                text = await self._analyst.analyze(reading)
        except Exception:
            logger.warning("Tarot analysis failed or timed out")
            return None
        if not self._guard.accepts(text, reading):
            logger.info("Tarot analysis rejected by the card guard")
            return None
        return text.strip()

    async def _settle(
        self,
        action: PendingAction,
        text: str,
        actor_id: int,
        language: str,
        sent_message_id: int | None,
    ) -> None:
        """Cache and remember the analysis only once it is in the chat."""
        try:
            if sent_message_id is None:
                return
            await self._pending.merge_payload(action.id, {ANALYSIS_PAYLOAD_KEY: text})
            await self._messages.add(
                chat_id=action.chat_id,
                thread_id=action.thread_id,
                user_id=actor_id,
                role="assistant",
                content=f"{catalog(language).TAROT_ANALYSIS}: {text}",
            )
            await self._messages.add_bot_message(
                chat_id=action.chat_id,
                message_id=sent_message_id,
                user_id=actor_id,
                snippet=text,
            )
        finally:
            self._in_flight.discard(action.id)
