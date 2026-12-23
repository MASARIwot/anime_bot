"""Deal a hash-seeded tarot spread from the in-process Rider–Waite–Smith deck."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from yuko.data.tarot import TarotCard, TarotDeck
from yuko.domain.tarot import (
    FOLLOW_UP_DEAL_WINDOW,
    GROUP_REPEAT_WINDOW,
    SPREAD_TTL_DAYS,
    TAROT_ANALYSIS_VERB,
    TAROT_SPREAD_KIND,
    DealtCard,
    DealtSpread,
    TarotAnalysisInput,
    TarotQuestion,
    TarotSpreadAsk,
    TarotSpreadPrompt,
    continue_follow_up_question,
    daily_seed,
    deal_from_seed,
    parse_tarot_follow_up_deal,
    parse_tarot_spread_ask,
    spread_question,
    spread_seed,
    tarot_question,
)
from yuko.domain.turn import OutgoingMessage, TurnRequest
from yuko.domain.view import Button, CallbackOutcome, PresentMode, Screen
from yuko.i18n import catalog
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.services.memory import callback_data
from yuko.services.tarot_reader import TarotReader, escape

_PAGE_VERBS = {"p0": 0, "p1": 1, "p2": 2}
# «Карта дня» turns over at local midnight for the café's (Ukrainian) crowd.
DAILY_CARD_ZONE = ZoneInfo("Europe/Kyiv")
_GROUP_TYPES = frozenset({"group", "supergroup"})
_ANALYSIS_CARD_COUNT = 3
Clock = Callable[[], datetime]


@dataclass(frozen=True, slots=True)
class TarotPage:
    """One dealt card on its page. Photo, caption and media cache key all come from it."""

    index: int
    position: str
    hit: DealtCard
    card: TarotCard
    caption: str

    @property
    def photo_path(self) -> str | None:
        path = self.card.image_path
        return str(path) if path.is_file() else None

    @property
    def cache_key(self) -> str:
        return f"tarot:{self.card.key}"


@dataclass(frozen=True, slots=True)
class TarotSpreadView:
    """One Telegram reply: current card photo, caption, optional pager."""

    message: OutgoingMessage
    screen: Screen | None = None
    prompt: TarotSpreadPrompt | None = None
    page: TarotPage | None = None
    # Every dealt card in plain text, kept in chat history for follow-up questions.
    history_text: str = ""
    repeat: bool = False


@dataclass(frozen=True, slots=True)
class _LastDeal:
    at: datetime
    ask_key: str


class RecentGroupDeals:
    """When each person last got a deal in each group, and for which ask, kept in process memory.

    Inside ``window`` a second ask is a repeat, except a re-deal verb
    («а тепер розкидай…») that is not the very same ask again.
    """

    def __init__(self, window: timedelta = GROUP_REPEAT_WINDOW) -> None:
        self._window = window
        self._last: dict[tuple[int, int], _LastDeal] = {}

    def is_repeat(self, chat_id: int, user_id: int, ask: TarotSpreadAsk, *, now: datetime) -> bool:
        last = self._last.get((chat_id, user_id))
        if last is None or now - last.at > self._window:
            return False
        return not ask.redeal or ask.repeat_key == last.ask_key

    def note(self, chat_id: int, user_id: int, ask: TarotSpreadAsk, *, now: datetime) -> None:
        self._last = {
            key: last for key, last in self._last.items() if now - last.at <= self._window
        }
        self._last[(chat_id, user_id)] = _LastDeal(at=now, ask_key=ask.repeat_key)


class TarotSpreadService:
    """Turn a spread ask into one photo reply with a short synthesis.

    Dealing never calls a model. ``analysis_enabled`` only adds the opt-in
    «Аналіз Юко» button to three-card spreads; the press is handled elsewhere.
    """

    def __init__(
        self,
        pending: PendingActionRepository | None = None,
        deck: TarotDeck | None = None,
        *,
        clock: Clock | None = None,
        recent: RecentGroupDeals | None = None,
        reader: TarotReader | None = None,
        analysis_enabled: bool = False,
    ) -> None:
        self._pending = pending
        self._deck = deck if deck is not None else TarotDeck()
        cards = {card.key: card for card in self._deck.cards()}
        self._reader = reader if reader is not None else TarotReader(cards)
        self._clock: Clock = clock or (lambda: datetime.now(timezone.utc))
        self._recent = recent if recent is not None else RecentGroupDeals()
        self._analysis_enabled = analysis_enabled

    @property
    def reader(self) -> TarotReader:
        return self._reader

    def cards(self) -> tuple[TarotCard, ...]:
        return tuple(self._deck.cards())

    def parse(self, text: str) -> TarotSpreadAsk | None:
        return parse_tarot_spread_ask(text)

    def deal_for_request(
        self,
        request: TurnRequest,
        ask: TarotSpreadAsk,
    ) -> tuple[DealtCard, ...]:
        if ask.daily:
            seed = daily_seed(user_id=request.user_id, day=self._today())
        else:
            seed = spread_seed(
                chat_id=request.chat_id,
                message_id=request.telegram_message_id,
                ask_text=request.text,
                reply_text=request.reply_text,
                reply_to_message_id=request.reply_to_message_id,
                reply_to_bot=request.replies_to_bot,
            )
        keys = tuple(card.key for card in self._deck.cards())
        return deal_from_seed(seed, keys, count=ask.count)

    def question_for(self, request: TurnRequest) -> TarotQuestion | None:
        """The question the reading answers: a replied-to person's line first, then the ask.

        A reply to the bot never quotes the bot's own earlier answer.
        """
        read = spread_question(
            ask_text=request.text,
            reply_text=request.reply_text,
            reply_to_message_id=request.reply_to_message_id,
            reply_to_bot=request.replies_to_bot,
        )
        found = tarot_question(read)
        if found is None and read != request.text:
            found = tarot_question(request.text)
        return found

    async def _question_for_deal(
        self,
        request: TurnRequest,
        *,
        chat_id: int | None,
        thread_id: int,
    ) -> TarotQuestion | None:
        """The reading's question: a named ask keeps its own; a follow-up deal may keep the last collective subject.

        «а тепер розкидай … що буде далі» after a spread about Ukraine names no
        new subject, so the previous «в Україні» rides on the new question.
        """
        asked = self.question_for(request)
        if parse_tarot_spread_ask(request.text) is not None:
            return asked
        previous = await self.latest_spread(
            request.chat_id if chat_id is None else chat_id,
            thread_id,
        )
        return continue_follow_up_question(
            asked, None if previous is None else previous.question
        )

    def _today(self) -> date:
        return self._clock().astimezone(DAILY_CARD_ZONE).date()

    def messages_for(
        self,
        request: TurnRequest,
        *,
        language: str,
        ask: TarotSpreadAsk | None = None,
    ) -> tuple[OutgoingMessage, ...] | None:
        view = self.view_for(request, language=language, ask=ask)
        if view is None:
            return None
        return (view.message,)

    def view_for(
        self,
        request: TurnRequest,
        *,
        language: str,
        ask: TarotSpreadAsk | None = None,
        action_id: str | None = None,
        page: int = 0,
    ) -> TarotSpreadView | None:
        parsed = ask or parse_tarot_spread_ask(request.text)
        if parsed is None:
            return None
        dealt = self.deal_for_request(request, parsed)
        return self.view_for_dealt(
            dealt,
            language=language,
            page=page,
            action_id=action_id,
            question=self.question_for(request),
            daily=parsed.daily,
            odds=parsed.odds,
        )

    async def open_view(
        self,
        request: TurnRequest,
        *,
        language: str,
        ask: TarotSpreadAsk | None = None,
        chat_id: int | None = None,
        thread_id: int = 0,
    ) -> TarotSpreadView | None:
        """Deal the spread and, for three cards, open a public pager session.

        A second ask from the same person in a group within
        ``GROUP_REPEAT_WINDOW`` gets a short text line instead of another photo,
        unless it is a new re-deal ask (``TarotSpreadAsk.redeal``).
        """
        parsed = ask or parse_tarot_spread_ask(request.text)
        if parsed is None:
            return None
        now = self._clock()
        in_group = request.chat_type in _GROUP_TYPES
        if in_group and self._recent.is_repeat(request.chat_id, request.user_id, parsed, now=now):
            return self._repeat_view(language=language, daily=parsed.daily)
        dealt = self.deal_for_request(request, parsed)
        question = await self._question_for_deal(
            request, chat_id=chat_id, thread_id=thread_id
        )
        if in_group:
            self._recent.note(request.chat_id, request.user_id, parsed, now=now)
        action_id = None
        if (
            parsed.count > 1
            and self._pending is not None
            and chat_id is not None
        ):
            stored = await self._pending.add(
                kind=TAROT_SPREAD_KIND,
                chat_id=chat_id,
                thread_id=thread_id,
                owner_user_id=None,
                expires_at=datetime.now(timezone.utc) + timedelta(days=SPREAD_TTL_DAYS),
                payload={
                    "language": language,
                    "count": parsed.count,
                    "cards": [
                        {"key": hit.key, "reversed": hit.reversed} for hit in dealt
                    ],
                    "question": (
                        None
                        if question is None
                        else {"text": question.text, "yes_no": question.yes_no}
                    ),
                    "odds": parsed.odds,
                },
            )
            action_id = stored.id
        return self.view_for_dealt(
            dealt,
            language=language,
            page=0,
            action_id=action_id,
            question=question,
            daily=parsed.daily,
            odds=parsed.odds,
        )

    def _repeat_view(self, *, language: str, daily: bool) -> TarotSpreadView:
        strings = catalog(language)
        text = strings.TAROT_DAILY_REPEAT if daily else strings.TAROT_GROUP_REPEAT
        return TarotSpreadView(message=OutgoingMessage(text=text), repeat=True, history_text=text)

    async def bind(self, action_id: str, message_id: int) -> None:
        if self._pending is None:
            return
        await self._pending.set_prompt_message_id(action_id, message_id)

    async def flip(
        self,
        payload: dict,
        verb: str,
        *,
        action_id: str,
        language: str,
        message_id: int | None,
        prompt_message_id: int | None,
    ) -> CallbackOutcome:
        strings = catalog(language)
        if not self.bound_to(message_id, prompt_message_id):
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        page = self._page_for_verb(verb, payload)
        if page is None:
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        dealt = self.dealt_from_payload(payload)
        if not dealt:
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        view = self.view_for_dealt(
            dealt,
            language=language,
            page=page,
            action_id=action_id,
            question=self.question_from_payload(payload),
            odds=bool(payload.get("odds")),
        )
        if view is None or view.screen is None or view.page is None:
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        return CallbackOutcome(
            post=view.screen,
            photo_path=view.page.photo_path,
            photo_caption=view.page.caption,
            cache_key=view.page.cache_key,
            changed=True,
            present=PresentMode.REPLACE,
            edit_only=True,
        )

    @staticmethod
    def bound_to(message_id: int | None, prompt_message_id: int | None) -> bool:
        """A pager or analysis tap counts only on the spread message it was bound to."""
        return (
            message_id is not None
            and prompt_message_id is not None
            and prompt_message_id == message_id
        )

    def analysis_input(self, payload: dict) -> TarotAnalysisInput | None:
        """The stored spread as «Аналіз Юко» reads it; ``None`` for anything but three cards."""
        dealt = self.dealt_from_payload(payload)
        if len(dealt) != _ANALYSIS_CARD_COUNT:
            return None
        language = "en" if payload.get("language") == "en" else "uk"
        return self._reader.analysis_input(
            dealt, language=language, question=self.question_from_payload(payload)
        )

    def synthesis_for(
        self,
        dealt: tuple[DealtCard, ...],
        *,
        language: str,
    ) -> str:
        """One short reading of the spread, with its next step."""
        return self._reader.synthesis(dealt, language=language)

    def answer_for(
        self,
        dealt: tuple[DealtCard, ...],
        question: TarotQuestion,
        *,
        language: str,
    ) -> str:
        """One short answer to the asked question, read from every card."""
        return self._reader.answer(dealt, question, language=language)

    def history_for(
        self,
        dealt: tuple[DealtCard, ...],
        *,
        language: str,
        question: TarotQuestion | None = None,
        daily: bool = False,
        odds: bool = False,
    ) -> str:
        """The whole spread as plain text: every card, its slot, side, and meaning."""
        return self._reader.history(
            dealt, language=language, question=question, daily=daily, odds=odds
        )

    def view_for_dealt(
        self,
        dealt: tuple[DealtCard, ...],
        *,
        language: str,
        page: int = 0,
        action_id: str | None = None,
        question: TarotQuestion | None = None,
        daily: bool = False,
        odds: bool = False,
    ) -> TarotSpreadView | None:
        if not dealt:
            return None
        english = language == "en"
        positions = self._reader.positions(dealt, english=english, daily=daily)
        current = self._page(
            dealt,
            page=page % len(dealt),
            positions=positions,
            english=english,
            question=question,
            odds=odds,
        )
        if current is None:
            return None
        history = self.history_for(
            dealt, language=language, question=question, daily=daily, odds=odds
        )
        message = OutgoingMessage(
            text=current.caption,
            html=True,
            photo_path=current.photo_path,
            reply_context=history,
        )
        screen = None
        prompt = None
        if action_id and len(dealt) > 1:
            screen = self._pager_screen(
                positions,
                page=current.index,
                language=language,
                action_id=action_id,
            )
            prompt = TarotSpreadPrompt(action_id=action_id)
        return TarotSpreadView(
            message=message,
            screen=screen,
            prompt=prompt,
            page=current,
            history_text=history,
        )

    def _page(
        self,
        dealt: tuple[DealtCard, ...],
        *,
        page: int,
        positions: tuple[str, ...],
        english: bool,
        question: TarotQuestion | None = None,
        odds: bool = False,
    ) -> TarotPage | None:
        hit = dealt[page]
        card = self._reader.card_for(hit)
        if card is None:
            return None
        one_card = len(dealt) == 1
        lines = [
            self._caption(
                card,
                hit,
                position=positions[page],
                english=english,
                include_meaning=not one_card,
            )
        ]
        reading = self._reader.slot_line(
            hit, page=page, count=len(dealt), english=english, question=question
        )
        if reading:
            lines.append(reading)
        if not one_card:
            lines.append("")
        lines.append(
            self._reader.reading(
                dealt, language="en" if english else "uk", question=question, odds=odds
            )
        )
        return TarotPage(
            index=page,
            position=positions[page],
            hit=hit,
            card=card,
            caption="\n".join(lines),
        )

    def _pager_screen(
        self,
        positions: tuple[str, ...],
        *,
        page: int,
        language: str,
        action_id: str,
    ) -> Screen:
        strings = catalog(language)
        count = len(positions)
        prev_page = (page - 1) % count
        next_page = (page + 1) % count
        nav = (
            Button(
                text=strings.TAROT_PREV,
                callback_data=callback_data(action_id, f"p{prev_page}"),
            ),
            Button(
                text=strings.TAROT_NEXT,
                callback_data=callback_data(action_id, f"p{next_page}"),
            ),
        )
        places = tuple(
            Button(
                text=(f"· {label} ·" if index == page else label),
                callback_data=callback_data(action_id, f"p{index}"),
            )
            for index, label in enumerate(positions)
        )
        rows: tuple[tuple[Button, ...], ...] = (nav, places)
        if self._analysis_enabled and count == _ANALYSIS_CARD_COUNT:
            analysis = Button(
                text=strings.TAROT_ANALYSIS,
                callback_data=callback_data(action_id, TAROT_ANALYSIS_VERB),
            )
            rows = (*rows, (analysis,))
        return Screen(text="", rows=rows, html=True)

    def _page_for_verb(self, verb: str, payload: dict) -> int | None:
        count = int(payload.get("count") or 0)
        if count < 2:
            return None
        if verb in _PAGE_VERBS:
            page = _PAGE_VERBS[verb]
            return page if page < count else None
        return None

    async def follow_up_ask(
        self, text: str, *, chat_id: int, thread_id: int = 0
    ) -> TarotSpreadAsk | None:
        """A bare deal verb («а тепер розкидай») right after a spread in this chat is a new deal.

        Ordinary asks («розкинь таро») go through ``parse`` and need no earlier spread.
        """
        ask = parse_tarot_follow_up_deal(text)
        if ask is None:
            return None
        if await self.latest_spread(chat_id, thread_id) is None:
            return None
        return ask

    async def latest_spread(
        self,
        chat_id: int,
        thread_id: int = 0,
        *,
        within: timedelta = FOLLOW_UP_DEAL_WINDOW,
    ) -> DealtSpread | None:
        """The newest three-card spread dealt in this chat topic within ``within``."""
        if self._pending is None:
            return None
        actions = await self._pending.list_open_in_chat(chat_id, thread_id, kind=TAROT_SPREAD_KIND)
        if not actions:
            return None
        latest = max(actions, key=lambda action: action.created_at)
        # ``created_at`` is database wall time, like the ``expires_at`` this service writes.
        if datetime.now(timezone.utc) - latest.created_at > within:
            return None
        return self.spread_from_payload(latest.payload)

    async def spread_for_message(self, chat_id: int, message_id: int) -> DealtSpread | None:
        """The spread dealt in one bot message, read from its stored deal."""
        if self._pending is None:
            return None
        action = await self._pending.find_for_prompt(chat_id, message_id, kind=TAROT_SPREAD_KIND)
        if action is None:
            return None
        return self.spread_from_payload(action.payload)

    def spread_from_payload(self, payload: dict) -> DealtSpread | None:
        dealt = self.dealt_from_payload(payload)
        if not dealt:
            return None
        return DealtSpread(
            cards=dealt,
            question=self.question_from_payload(payload),
            language="en" if payload.get("language") == "en" else "uk",
        )

    def dealt_from_payload(self, payload: dict) -> tuple[DealtCard, ...]:
        raw = payload.get("cards") or []
        dealt: list[DealtCard] = []
        for item in raw:
            if not isinstance(item, dict) or not item.get("key"):
                return ()
            dealt.append(
                DealtCard(key=str(item["key"]), reversed=bool(item.get("reversed")))
            )
        return tuple(dealt)

    def question_from_payload(self, payload: dict) -> TarotQuestion | None:
        raw = payload.get("question")
        if not isinstance(raw, dict) or not str(raw.get("text") or "").strip():
            return None
        return TarotQuestion(text=str(raw["text"]), yes_no=bool(raw.get("yes_no")))

    def _caption(
        self,
        card: TarotCard,
        hit: DealtCard,
        *,
        position: str,
        english: bool,
        include_meaning: bool = True,
    ) -> str:
        title = card.title_en if english else card.title_uk
        if hit.reversed:
            title = f"{title} · reversed" if english else f"{title} · перевернута"
        lines = [f"<b>{escape(position)} — {escape(title)}</b>"]
        if include_meaning:
            meaning = self._reader.meaning(card, hit, english=english)
            if meaning:
                lines.append(escape(meaning))
        if not Path(card.image_path).is_file():
            lines.append(
                "Card image is missing from the deck."
                if english
                else "Зображення карти немає в колоді."
            )
        return "\n".join(lines)
