"""Deal a hash-seeded tarot spread from the in-process Rider–Waite–Smith deck."""

from __future__ import annotations

import html
from pathlib import Path

from yuko.data.tarot import TarotCard, TarotDeck
from yuko.domain.tarot import (
    DealtCard,
    TarotSpreadAsk,
    deal_from_seed,
    parse_tarot_spread_ask,
    spread_seed,
)
from yuko.domain.turn import OutgoingMessage, TurnRequest

_POSITIONS_UK = {
    1: ("Карта",),
    3: ("Минуле", "Зараз", "Далі"),
}
_POSITIONS_EN = {
    1: ("Card",),
    3: ("Past", "Now", "Next"),
}


def escape(value: object) -> str:
    return html.escape(str(value or ""), quote=False)


class TarotSpreadService:
    """Turn a spread ask into short photo captions from a stable hash deal."""

    def __init__(self, deck: TarotDeck | None = None) -> None:
        self._deck = deck if deck is not None else TarotDeck()

    def parse(self, text: str) -> TarotSpreadAsk | None:
        return parse_tarot_spread_ask(text)

    def deal_for_request(
        self,
        request: TurnRequest,
        ask: TarotSpreadAsk,
    ) -> tuple[DealtCard, ...]:
        seed = spread_seed(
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
        parsed = ask or parse_tarot_spread_ask(request.text)
        if parsed is None:
            return None
        cards = {card.key: card for card in self._deck.cards()}
        dealt = self.deal_for_request(request, parsed)
        english = language == "en"
        positions = (_POSITIONS_EN if english else _POSITIONS_UK).get(parsed.count)
        if positions is None:
            positions = tuple(str(index) for index in range(1, parsed.count + 1))
        messages: list[OutgoingMessage] = []
        dealt_cards: list[tuple[str, TarotCard, DealtCard]] = []
        for position, hit in zip(positions, dealt, strict=True):
            card = cards[hit.key]
            dealt_cards.append((position, card, hit))
            messages.append(
                OutgoingMessage(
                    text=self._caption(card, hit, position=position, english=english),
                    html=True,
                    photo_path=self._photo_path(card),
                )
            )
        messages.append(
            OutgoingMessage(
                text=self._spread_meaning(dealt_cards, english=english),
                html=True,
            )
        )
        return tuple(messages)

    def _photo_path(self, card: TarotCard) -> str | None:
        path = card.image_path
        return str(path) if path.is_file() else None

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

    def _spread_meaning(
        self,
        dealt_cards: list[tuple[str, TarotCard, DealtCard]],
        *,
        english: bool,
    ) -> str:
        bits: list[str] = []
        for position, card, hit in dealt_cards:
            meaning = self._card_meaning(card, hit, english=english).rstrip(".")
            bits.append(f"{position.lower()} — {meaning}")
        if english:
            lead = "The spread:" if len(dealt_cards) > 1 else "This card:"
        else:
            lead = "Разом:" if len(dealt_cards) > 1 else "Ця карта:"
        return f"<b>{escape(lead)}</b> {escape('; '.join(bits))}."
