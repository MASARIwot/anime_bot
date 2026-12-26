"""«Аналіз Юко»: the opt-in model reading behind a three-card spread's button.

One model call on the first press, checked against the dealt cards and cut of
sentences that repeat the template already on the spread, sent as a reply to
the spread, then cached in the spread's pending payload. Dealing a spread
never comes here.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterable, Sequence
from functools import partial

from yuko.agents.tarot_analysis import TarotAnalyst
from yuko.data.tarot import TarotCard
from yuko.domain.forecast import gives_percentages
from yuko.domain.tarot import TarotAnalysisInput
from yuko.domain.view import CallbackOutcome, CallbackReply
from yuko.domain.watch import PendingAction
from yuko.i18n import catalog
from yuko.repositories.messages import MessageRepository
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.services.tarot import TarotSpreadService
from yuko.services.tarot_guard import TarotCardMentions, contradicts_caption_verdict

logger = logging.getLogger(__name__)

ANALYSIS_PAYLOAD_KEY = "analysis"
# Under Telegram's callback answer window, so the failure toast still shows.
DEFAULT_ANALYSIS_TIMEOUT_SECONDS = 12.0
ANALYSIS_MAX_CHARS = 2000
# Share of a template sentence's words a reply sentence must carry to count as its echo.
ECHO_OVERLAP = 0.6
_MIN_ECHO_STEMS = 3
_STEM_LENGTH = 5
_CHAIN_ARROW = "→"
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
_WORD = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)*")


def _sentences(text: str) -> list[str]:
    return [part for part in _SENTENCE_END.split(text.strip()) if part.strip()]


def _stems(text: str) -> frozenset[str]:
    words = _WORD.findall(text.lower().replace("’", "'"))
    return frozenset(word[:_STEM_LENGTH] for word in words if len(word) >= _MIN_ECHO_STEMS)


class TemplateEcho:
    """Drop the sentences of a model reading that restate the template on the spread.

    The spread message already shows «Разом» (the card chain, how the cards
    relate, the reversed cards) and the next step, so «Аналіз Юко» must not
    say them again. Card titles are blanked before comparing, so only the
    reading's own words count. The first sentence that names a dealt card is
    always kept, so every card is still read once.
    """

    def __init__(self, mentions: TarotCardMentions) -> None:
        self._mentions = mentions

    def trim(self, text: str, reading: TarotAnalysisInput, keys: Sequence[str]) -> str:
        template = self._template_stems(reading, keys)
        seen: set[str] = set()
        kept: list[str] = []
        for sentence in _sentences(text):
            named = set(self._mentions.named(sentence, keys))
            first_read = bool(named - seen)
            seen |= named
            if first_read or not self._echoes(sentence, template, keys, step=reading.step):
                kept.append(sentence)
        return " ".join(kept)

    def _template_stems(
        self, reading: TarotAnalysisInput, keys: Sequence[str]
    ) -> tuple[frozenset[str], ...]:
        lead, _, body = reading.together.partition(":")
        parts = _sentences(body if body else lead)
        if reading.step:
            parts.append(reading.step)
        stems = (_stems(self._mentions.masked(part, keys)) for part in parts)
        return tuple(group for group in stems if len(group) >= _MIN_ECHO_STEMS)

    def _echoes(
        self,
        sentence: str,
        template: tuple[frozenset[str], ...],
        keys: Sequence[str],
        *,
        step: str,
    ) -> bool:
        if _CHAIN_ARROW in sentence:
            return True
        if step and step.lower() in sentence.lower():
            return True
        words = _stems(self._mentions.masked(sentence, keys))
        return any(len(group & words) >= ECHO_OVERLAP * len(group) for group in template)


class TarotAnalysisGuard:
    """Keep a model reading to the dealt cards and off the template it explains."""

    def __init__(self, cards: Iterable[TarotCard]) -> None:
        cards = tuple(cards)
        self._mentions = TarotCardMentions(cards)
        self._echo = TemplateEcho(self._mentions)
        self._keys_by_title: dict[str, str] = {}
        for card in cards:
            self._keys_by_title[card.title_uk] = card.key
            self._keys_by_title[card.title_en] = card.key

    def clean(self, text: str, reading: TarotAnalysisInput) -> str | None:
        """The reading without template echoes, or ``None`` when what is left fails the guard."""
        trimmed = self._echo.trim((text or "").strip(), reading, self._keys(reading))
        return trimmed if self.accepts(trimmed, reading) else None

    def accepts(self, text: str, reading: TarotAnalysisInput) -> bool:
        """Every dealt card named, no other card, no invented odds, the caption
        yes/no kept, and short enough to send."""
        body = (text or "").strip()
        if not body or len(body) > ANALYSIS_MAX_CHARS or gives_percentages(body):
            return False
        if contradicts_caption_verdict(body, reading.answer):
            return False
        keys = self._keys(reading)
        if self._mentions.missing(body, keys, language=reading.language):
            return False
        return not self._mentions.names_other_card(body, keys)

    def _keys(self, reading: TarotAnalysisInput) -> list[str]:
        return [self._keys_by_title.get(card.title, "") for card in reading.cards]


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
        cleaned = self._guard.clean(text, reading)
        if cleaned is None:
            logger.info("Tarot analysis rejected by the card guard")
        return cleaned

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
