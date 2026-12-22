"""Deal a hash-seeded tarot spread from the in-process Rider–Waite–Smith deck."""

from __future__ import annotations

import html
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from yuko.data.tarot import TarotCard, TarotDeck
from yuko.data.tarot_reading import MOTIF_EN, MOTIF_UK, SPREAD_CUES, SpreadCue
from yuko.domain.tarot import (
    SPREAD_READING_GUIDANCE,
    SPREAD_TTL_DAYS,
    TAROT_SPREAD_KIND,
    DealtCard,
    TarotSpreadAsk,
    TarotSpreadPrompt,
    deal_from_seed,
    parse_tarot_spread_ask,
    spread_seed,
)
from yuko.domain.turn import OutgoingMessage, TurnRequest
from yuko.domain.view import Button, CallbackOutcome, PresentMode, Screen
from yuko.i18n import catalog
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.services.memory import callback_data

_POSITIONS_UK = {
    1: ("Карта",),
    3: ("Минуле", "Зараз", "Далі"),
}
_POSITIONS_EN = {
    1: ("Card",),
    3: ("Past", "Now", "Next"),
}
_PAGE_VERBS = {"p0": 0, "p1": 1, "p2": 2}


def escape(value: object) -> str:
    return html.escape(str(value or ""), quote=False)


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


class TarotSpreadService:
    """Turn a spread ask into one photo reply with a short synthesis."""

    def __init__(
        self,
        pending: PendingActionRepository | None = None,
        deck: TarotDeck | None = None,
    ) -> None:
        self._pending = pending
        self._deck = deck if deck is not None else TarotDeck()
        self._cards = {card.key: card for card in self._deck.cards()}

    def parse(self, text: str) -> TarotSpreadAsk | None:
        return parse_tarot_spread_ask(text)

    def deal_for_request(
        self,
        request: TurnRequest,
        ask: TarotSpreadAsk,
    ) -> tuple[DealtCard, ...]:
        seed = spread_seed(
            chat_id=request.chat_id,
            message_id=request.telegram_message_id,
            ask_text=request.text,
            reply_text=request.reply_text,
            reply_to_message_id=request.reply_to_message_id,
        )
        keys = tuple(card.key for card in self._deck.cards())
        return deal_from_seed(seed, keys, count=ask.count)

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
        """Deal the spread and, for three cards, open a public pager session."""
        parsed = ask or parse_tarot_spread_ask(request.text)
        if parsed is None:
            return None
        dealt = self.deal_for_request(request, parsed)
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
                },
            )
            action_id = stored.id
        return self.view_for_dealt(
            dealt,
            language=language,
            page=0,
            action_id=action_id,
        )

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
        if (
            message_id is None
            or prompt_message_id is None
            or prompt_message_id != message_id
        ):
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        page = self._page_for_verb(verb, payload)
        if page is None:
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        dealt = self._dealt_from_payload(payload)
        if not dealt:
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        view = self.view_for_dealt(
            dealt,
            language=language,
            page=page,
            action_id=action_id,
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

    def synthesis_for(
        self,
        dealt: tuple[DealtCard, ...],
        *,
        language: str,
    ) -> str:
        """One short reading of the spread. Follows ``SPREAD_READING_GUIDANCE``."""
        _ = SPREAD_READING_GUIDANCE
        english = language == "en"
        if len(dealt) == 1:
            return self._one_card_summary(dealt[0], english=english)
        return self._three_card_synthesis(dealt, english=english)

    def view_for_dealt(
        self,
        dealt: tuple[DealtCard, ...],
        *,
        language: str,
        page: int = 0,
        action_id: str | None = None,
    ) -> TarotSpreadView | None:
        if not dealt:
            return None
        english = language == "en"
        positions = (_POSITIONS_EN if english else _POSITIONS_UK).get(len(dealt))
        if positions is None:
            positions = tuple(str(index) for index in range(1, len(dealt) + 1))
        current = self._page(dealt, page=page % len(dealt), positions=positions, english=english)
        if current is None:
            return None
        message = OutgoingMessage(
            text=current.caption,
            html=True,
            photo_path=current.photo_path,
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
        return TarotSpreadView(message=message, screen=screen, prompt=prompt, page=current)

    def _page(
        self,
        dealt: tuple[DealtCard, ...],
        *,
        page: int,
        positions: tuple[str, ...],
        english: bool,
    ) -> TarotPage | None:
        hit = dealt[page]
        card = self._card_for(hit)
        if card is None:
            return None
        lines = [self._caption(card, hit, position=positions[page], english=english)]
        reading = self._position_reading(hit, page=page, count=len(dealt), english=english)
        if reading:
            lines.append(reading)
        lines.append("")
        lines.append(self.synthesis_for(dealt, language="en" if english else "uk"))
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
        return Screen(text="", rows=(nav, places), html=True)

    def _page_for_verb(self, verb: str, payload: dict) -> int | None:
        count = int(payload.get("count") or 0)
        if count < 2:
            return None
        if verb in _PAGE_VERBS:
            page = _PAGE_VERBS[verb]
            return page if page < count else None
        return None

    def _dealt_from_payload(self, payload: dict) -> tuple[DealtCard, ...]:
        raw = payload.get("cards") or []
        dealt: list[DealtCard] = []
        for item in raw:
            if not isinstance(item, dict) or not item.get("key"):
                return ()
            dealt.append(
                DealtCard(key=str(item["key"]), reversed=bool(item.get("reversed")))
            )
        return tuple(dealt)

    def _card_for(self, hit: DealtCard) -> TarotCard | None:
        return self._cards.get(hit.key)

    def _caption(
        self,
        card: TarotCard,
        hit: DealtCard,
        *,
        position: str,
        english: bool,
    ) -> str:
        title = card.title_en if english else card.title_uk
        if hit.reversed:
            title = f"{title} · reversed" if english else f"{title} · перевернута"
        lines = [f"<b>{escape(position)} — {escape(title)}</b>"]
        meaning = self._card_meaning(card, hit, english=english)
        if meaning:
            lines.append(escape(meaning))
        if not Path(card.image_path).is_file():
            lines.append(
                "Card image is missing from the deck."
                if english
                else "Зображення карти немає в колоді."
            )
        return "\n".join(lines)

    def _card_meaning(self, card: TarotCard, hit: DealtCard, *, english: bool) -> str:
        blurb = (card.blurb_en if english else card.blurb_uk).strip()
        if not blurb:
            return ""
        if not hit.reversed:
            return blurb
        softened = blurb[0].lower() + blurb[1:] if blurb else blurb
        if english:
            return f"Reversed: weaker or opposite — {softened}"
        return f"Перевернута: слабше або навпаки — {softened}"

    def _one_card_summary(self, hit: DealtCard, *, english: bool) -> str:
        card = self._card_for(hit)
        if card is None:
            return ""
        meaning = self._card_meaning(card, hit, english=english).rstrip(".")
        lead = "This card:" if english else "Ця карта:"
        return f"<b>{escape(lead)}</b> {escape(meaning)}."

    def _position_reading(
        self,
        hit: DealtCard,
        *,
        page: int,
        count: int,
        english: bool,
    ) -> str:
        """This card read in its own slot, so every page says something of its own."""
        cue = self._cue_for(hit)
        if cue is None or count != 3:
            return ""
        hold = self._hold(hit, cue, english=english)
        # Hold cues are accusative («важку ношу»), so every frame takes a transitive verb.
        frames = _POSITION_FRAMES_EN if english else _POSITION_FRAMES_UK
        return f"<i>{escape(frames[page].format(hold=hold))}</i>"

    def _three_card_synthesis(
        self,
        dealt: tuple[DealtCard, ...],
        *,
        english: bool,
    ) -> str:
        """Read Past / Now / Next together from the dealt cards: their names,
        how their motifs relate, how many lie reversed, and the next step."""
        lead = "The spread:" if english else "Разом:"
        cues = [self._cue_for(hit) for hit in dealt]
        cards = [self._card_for(hit) for hit in dealt]
        if len(dealt) != 3 or any(cue is None for cue in cues) or any(card is None for card in cards):
            return f"<b>{escape(lead)}</b>"
        past, now, nxt = (cue for cue in cues if cue is not None)
        titles = [
            (card.title_en if english else card.title_uk) for card in cards if card is not None
        ]
        chain = " → ".join(titles) + "."
        theme = self._theme(past.motif, now.motif, nxt.motif, english=english)
        orientation = self._orientation(dealt, titles, english=english)
        step = self._step(dealt[2], nxt, english=english)
        advice = (
            f"Next step: {step}." if english else f"Наступний крок: {step}."
        )
        body = " ".join(part for part in (chain, theme, orientation, advice) if part)
        return f"<b>{escape(lead)}</b> {escape(body)}"

    def _cue_for(self, hit: DealtCard) -> SpreadCue | None:
        return SPREAD_CUES.get(hit.key)

    def _hold(self, hit: DealtCard, cue: SpreadCue, *, english: bool) -> str:
        if hit.reversed:
            return cue.hold_rev_en if english else cue.hold_rev_uk
        return cue.hold_en if english else cue.hold_uk

    def _step(self, hit: DealtCard, cue: SpreadCue, *, english: bool) -> str:
        if hit.reversed:
            return cue.step_rev_en if english else cue.step_rev_uk
        return cue.step_en if english else cue.step_uk

    def _theme(
        self,
        past: str,
        now: str,
        nxt: str,
        *,
        english: bool,
    ) -> str:
        """One sentence whose shape follows how the three motifs relate."""
        labels = MOTIF_EN if english else MOTIF_UK
        p, n, x = (labels.get(motif, motif) for motif in (past, now, nxt))
        # Motif labels are nominative, so every slot here is a subject; present tense
        # keeps the verbs free of gender agreement.
        if english:
            if past == now == nxt:
                return f"All three cards speak of one thing: {p} runs through the whole spread."
            if past == now:
                return f"{_capital(p)} still holds both the past and the present, and {x} comes next."
            if now == nxt:
                return f"{_capital(p)} stays behind; from now on {n} leads."
            if past == nxt:
                return f"{_capital(n)} is only a breather: {p} from the past returns ahead."
            return f"{_capital(p)} and {n} pull in different directions, and {x} waits ahead."
        if past == now == nxt:
            return f"Усі три карти про одне: {p} тягнеться крізь увесь розклад."
        if past == now:
            return f"{_capital(p)} ще тримає і минуле, і теперішнє, а далі на зміну приходить {x}."
        if now == nxt:
            return f"{_capital(p)} лишається позаду: тепер і далі головне — {n}."
        if past == nxt:
            return f"{_capital(n)} зараз — лише перепочинок: {p} з минулого повертається далі."
        return f"{_capital(p)} і {n} тягнуть у різні боки, а далі чекає {x}."

    def _orientation(
        self,
        dealt: tuple[DealtCard, ...],
        titles: list[str],
        *,
        english: bool,
    ) -> str:
        reversed_titles = [title for hit, title in zip(dealt, titles) if hit.reversed]
        if not reversed_titles:
            return ""
        if len(reversed_titles) == 1:
            title = reversed_titles[0]
            if english:
                return f"{title} lies reversed: its force is weaker for now."
            return f"{title} лежить перевернутою картою: там сила поки слабша."
        if len(reversed_titles) == 2:
            if english:
                return "Two cards lie reversed: do not force it, let the matter ripen."
            return "Дві карти перевернуті: не форсуй, дай справі дозріти."
        if english:
            return "All three cards lie reversed: better to slow down than to push."
        return "Усі три карти перевернуті: зараз краще пригальмувати, ніж тиснути."


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


_POSITION_FRAMES_UK = (
    "Минуле ще тримає {hold}.",
    "Зараз ти маєш {hold}.",
    "Далі ти зустрінеш {hold}.",
)
_POSITION_FRAMES_EN = (
    "The past still holds {hold}.",
    "Now you have {hold}.",
    "Ahead you meet {hold}.",
)
