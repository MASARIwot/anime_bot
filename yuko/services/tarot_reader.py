"""Deterministic text for a dealt spread: slot lines, «Разом», the answer, history.

No model and no I/O: the same deal and question always read the same way.
"""

from __future__ import annotations

import html
import re
from collections.abc import Mapping
from dataclasses import dataclass

from yuko.data.tarot import TarotCard
from yuko.data.tarot_reading import (
    ANSWER_TONE_EN,
    ANSWER_TONE_PACE,
    ANSWER_TONE_UK,
    MOTIF_EN,
    MOTIF_UK,
    PACE_LEAN_EN,
    PACE_LEAN_UK,
    SPREAD_CUES,
    SpreadCue,
    motif_yes_no,
    paces_clash,
    step_pace,
)
from yuko.data.tarot_reversed import REVERSED_MEANINGS
from yuko.data.tarot_spoken import spoken_note
from yuko.domain.tarot import (
    SPREAD_READING_GUIDANCE,
    AnalysisCard,
    DealtCard,
    DealtSpread,
    TarotAnalysisInput,
    TarotQuestion,
    YesNoPolarity,
)

_POSITIONS_UK = {
    1: ("Карта",),
    3: ("Минуле", "Зараз", "Далі"),
}
_POSITIONS_EN = {
    1: ("Card",),
    3: ("Past", "Now", "Next"),
}
_DAILY_POSITION_UK = ("Карта дня",)
_DAILY_POSITION_EN = ("Card of the day",)

MOOD_LINE_UK = "Це настрій карт, а не прогноз подій."
MOOD_LINE_EN = "This is the mood of the cards, not a forecast of events."
ODDS_LINE_UK = "Відсотків і шансів карти не дають: це настрій карт, а не прогноз подій."
ODDS_LINE_EN = "The cards give no odds or percentages: this is their mood, not a forecast of events."

_SUITS_UK = {
    "wands": "Жезли (вогонь, дія)",
    "cups": "Кубки (почуття)",
    "swords": "Мечі (думка, слово)",
    "pentacles": "Пентаклі (матеріальне, дім)",
}
_SUITS_EN = {
    "wands": "Wands (fire, action)",
    "cups": "Cups (feeling)",
    "swords": "Swords (thought, word)",
    "pentacles": "Pentacles (material, home)",
}


def escape(value: object) -> str:
    return html.escape(str(value or ""), quote=False)


def plain_text(caption: str) -> str:
    """Caption HTML as the plain text a chat history keeps."""
    return html.unescape(re.sub(r"<[^>]+>", "", caption))


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


@dataclass(frozen=True, slots=True)
class _Voice:
    """Who the reading speaks to: the asker, or nobody in particular."""

    # Hold cues are accusative («важку ношу»), so every frame takes a transitive verb.
    # No adverb in the frames: holds carry their own («ще тіснішу пастку»).
    frames_uk: tuple[str, str, str]
    frames_en: tuple[str, str, str]
    two_reversed_uk: str
    two_reversed_en: str


_PERSONAL = _Voice(
    frames_uk=("Минуле тримає {hold}.", "Зараз ти маєш {hold}.", "Далі ти зустрінеш {hold}."),
    frames_en=("The past holds {hold}.", "Now you have {hold}.", "Ahead you meet {hold}."),
    two_reversed_uk="Дві карти перевернуті: не форсуй, дай справі дозріти.",
    two_reversed_en="Two cards lie reversed: do not force it, let the matter ripen.",
)
# A question about a place or a group («в Україні») is nobody's personal fate.
_COLLECTIVE = _Voice(
    frames_uk=("Минуле тримає {hold}.", "Зараз карти показують {hold}.", "Далі карти малюють {hold}."),
    frames_en=("The past holds {hold}.", "The present shows {hold}.", "Ahead the cards show {hold}."),
    two_reversed_uk="Дві карти перевернуті: справі треба дозріти, без поспіху.",
    two_reversed_en="Two cards lie reversed: the matter needs time to ripen.",
)


def _voice_for(question: TarotQuestion | None) -> _Voice:
    return _COLLECTIVE if question is not None and question.collective else _PERSONAL


class TarotReader:
    """Read a dealt spread from the deck and its cue table."""

    def __init__(self, cards: Mapping[str, TarotCard]) -> None:
        self._cards = cards

    def card_for(self, hit: DealtCard) -> TarotCard | None:
        return self._cards.get(hit.key)

    def positions(
        self,
        dealt: tuple[DealtCard, ...],
        *,
        english: bool,
        daily: bool = False,
    ) -> tuple[str, ...]:
        if daily and len(dealt) == 1:
            return _DAILY_POSITION_EN if english else _DAILY_POSITION_UK
        positions = (_POSITIONS_EN if english else _POSITIONS_UK).get(len(dealt))
        if positions is None:
            positions = tuple(str(index) for index in range(1, len(dealt) + 1))
        return positions

    def meaning(self, card: TarotCard, hit: DealtCard, *, english: bool) -> str:
        """The upright blurb, or this card's own reversed meaning."""
        if hit.reversed:
            reversed_meaning = REVERSED_MEANINGS.get(card.key)
            if reversed_meaning is not None:
                return reversed_meaning.en if english else reversed_meaning.uk
        return (card.blurb_en if english else card.blurb_uk).strip()

    def slot_line(
        self,
        hit: DealtCard,
        *,
        page: int,
        count: int,
        english: bool,
        question: TarotQuestion | None = None,
    ) -> str:
        """This card read in its own slot, so every page says something of its own."""
        cue = SPREAD_CUES.get(hit.key)
        if cue is None or count != 3:
            return ""
        hold = self._hold(hit, cue, english=english)
        voice = _voice_for(question)
        frames = voice.frames_en if english else voice.frames_uk
        return f"<i>{escape(frames[page].format(hold=hold))}</i>"

    def lean(self, hit: DealtCard, *, english: bool) -> str:
        """How this card leans, never against its own step.

        The motif's tone («справа рушить») is used when its pace agrees with the
        step; a go-tone next to a hold-step («не зриватися без потреби») gives
        way to the step's own lean.
        """
        cue = SPREAD_CUES.get(hit.key)
        if cue is None:
            return ""
        side = 1 if hit.reversed else 0
        tone = (ANSWER_TONE_EN if english else ANSWER_TONE_UK)[cue.motif][side]
        pace = step_pace(hit.key, hit.reversed)
        if paces_clash(ANSWER_TONE_PACE[cue.motif][side], pace):
            return (PACE_LEAN_EN if english else PACE_LEAN_UK)[pace]
        return tone

    def synthesis(
        self,
        dealt: tuple[DealtCard, ...],
        *,
        language: str,
        advice: bool = True,
        question: TarotQuestion | None = None,
    ) -> str:
        """One short reading of the spread. Follows ``SPREAD_READING_GUIDANCE``.

        ``advice=False`` leaves the next step to the answer line below it.
        """
        _ = SPREAD_READING_GUIDANCE
        english = language == "en"
        if len(dealt) == 1:
            return self._one_card_summary(dealt[0], english=english)
        return self._three_card_synthesis(
            dealt, english=english, advice=advice, voice=_voice_for(question)
        )

    def answer(
        self,
        dealt: tuple[DealtCard, ...],
        question: TarotQuestion,
        *,
        language: str,
        mood_line: bool = True,
    ) -> str:
        """One short answer read from every card: where it came from, the present, the outcome's lean and step.

        ``mood_line=False`` leaves the collective mood line to the odds line below it.
        """
        english = language == "en"
        cues = [SPREAD_CUES.get(hit.key) for hit in dealt]
        if not dealt or any(cue is None for cue in cues):
            return ""
        outcome = dealt[-1]
        lean = (
            self._yes_no(dealt, question, english=english)
            if question.yes_no
            else self.lean(outcome, english=english)
        )
        holds = [
            self._hold(hit, cue, english=english)
            for hit, cue in zip(dealt, cues)
            if cue is not None
        ]
        if english:
            lead = f"<b>Answer</b> to “{escape(question.text)}”:"
        else:
            lead = f"<b>Відповідь</b> на «{escape(question.text)}»:"
        if len(dealt) == 3:
            step = self._step(outcome, cues[-1], english=english)  # type: ignore[arg-type]
            past, now, nxt = holds
            if english:
                reading = (
                    f"The cards show {past} behind, {now} now and {nxt} ahead, "
                    f"so the key is to {step}."
                )
            else:
                reading = (
                    f"Карти показують позаду {past}, зараз — {now}, далі — {nxt}, "
                    f"тож головне — {step}."
                )
            line = f"{lead} {escape(lean)}. {escape(reading)}"
        elif english:
            line = f"{lead} {escape(lean)} — the cards show {escape(holds[-1])}."
        else:
            line = f"{lead} {escape(lean)} — карти показують {escape(holds[-1])}."
        if mood_line and question.collective:
            line = f"{line}\n{escape(MOOD_LINE_EN if english else MOOD_LINE_UK)}"
        return line

    def history(
        self,
        dealt: tuple[DealtCard, ...],
        *,
        language: str,
        question: TarotQuestion | None = None,
        daily: bool = False,
        odds: bool = False,
    ) -> str:
        """The whole spread as plain text: every card, its slot, side, and meaning."""
        english = language == "en"
        positions = self.positions(dealt, english=english, daily=daily)
        lead = "Tarot spread" if english else "Розклад таро"
        if daily:
            lead = "Card of the day" if english else "Карта дня"
        if question is not None:
            lead = f"{lead} “{question.text}”" if english else f"{lead} «{question.text}»"
        lines = [f"{lead}:"]
        for position, hit in zip(positions, dealt):
            card = self.card_for(hit)
            if card is None:
                continue
            meaning = self.meaning(card, hit, english=english)
            lines.append(f"{self._label(position, card, hit, english=english)}: {meaning}")
        lines.append(
            plain_text(self.reading(dealt, language=language, question=question, odds=odds))
        )
        return "\n".join(line for line in lines if line.strip())

    def labels(self, spread: DealtSpread) -> tuple[str, ...]:
        """«Минуле — Блазень (перевернута)» for every dealt card, in slot order."""
        english = spread.language == "en"
        positions = self.positions(spread.cards, english=english)
        labels: list[str] = []
        for position, hit in zip(positions, spread.cards):
            card = self.card_for(hit)
            if card is not None:
                labels.append(self._label(position, card, hit, english=english))
        return tuple(labels)

    def recap(self, spread: DealtSpread) -> str:
        """A short plain-text reading of every dealt card and the question, with no model."""
        lines = list(self.labels(spread))
        question = spread.question
        if question is None:
            lines.append(
                plain_text(self.synthesis(spread.cards, language=spread.language, question=None))
            )
        else:
            lines.append(plain_text(self.answer(spread.cards, question, language=spread.language)))
        return "\n".join(line for line in lines if line.strip())

    @staticmethod
    def _label(position: str, card: TarotCard, hit: DealtCard, *, english: bool) -> str:
        title = card.title_en if english else card.title_uk
        side = ""
        if hit.reversed:
            side = " (reversed)" if english else " (перевернута)"
        return f"{position} — {title}{side}"

    def reading(
        self,
        dealt: tuple[DealtCard, ...],
        *,
        language: str,
        question: TarotQuestion | None = None,
        odds: bool = False,
    ) -> str:
        """«Разом» and, for a question, the answer under it. The step sits in one of them only.

        ``odds`` (the asker wanted probabilities) ends the reading with a line that
        the cards give none.
        """
        summary = self.synthesis(
            dealt, language=language, advice=question is None, question=question
        )
        lines = [summary]
        if question is not None:
            answer = self.answer(dealt, question, language=language, mood_line=not odds)
            if answer:
                lines.append(answer)
        if odds:
            lines.append(escape(ODDS_LINE_EN if language == "en" else ODDS_LINE_UK))
        return "\n".join(lines)

    def analysis_input(
        self,
        dealt: tuple[DealtCard, ...],
        *,
        language: str,
        question: TarotQuestion | None,
    ) -> TarotAnalysisInput | None:
        """The structured reading «Аналіз Юко» explains; ``None`` when a card is unknown."""
        english = language == "en"
        positions = self.positions(dealt, english=english)
        cards: list[AnalysisCard] = []
        for position, hit in zip(positions, dealt):
            card = self.card_for(hit)
            if card is None:
                return None
            cards.append(
                AnalysisCard(
                    position=position,
                    title=card.title_en if english else card.title_uk,
                    reversed=hit.reversed,
                    meaning=self.meaning(card, hit, english=english),
                    arcana=self._arcana(card, english=english),
                )
            )
        together = plain_text(
            self.synthesis(dealt, language=language, advice=question is None, question=question)
        )
        answer = "" if question is None else plain_text(
            self.answer(dealt, question, language=language)
        )
        cue = SPREAD_CUES.get(dealt[-1].key) if dealt else None
        return TarotAnalysisInput(
            language="en" if english else "uk",
            cards=tuple(cards),
            question=question,
            together=together,
            answer=answer,
            step="" if cue is None else self._step(dealt[-1], cue, english=english),
        )

    def _arcana(self, card: TarotCard, *, english: bool) -> str:
        suit = card.key.split("-", 1)[0] if "-" in card.key else ""
        if not suit:
            return "Major Arcana" if english else "Старший аркан"
        return (_SUITS_EN if english else _SUITS_UK).get(suit, suit)

    def _yes_no(
        self,
        dealt: tuple[DealtCard, ...],
        question: TarotQuestion,
        *,
        english: bool,
    ) -> str:
        """A yes/no lean from the card meanings and the question, not the upright count.

        Each card scores +1, 0, or -1 from its motif and side. A question about
        a bad result («чи він провалиться») flips that score, so care and
        invitation do not answer «так» to a failure ask.
        """
        score = 0
        for hit in dealt:
            cue = SPREAD_CUES.get(hit.key)
            if cue is not None:
                score += motif_yes_no(cue.motif, hit.reversed)
        if question.polarity is YesNoPolarity.UNFAVORABLE:
            score = -score
        if score * 2 > len(dealt):
            return "yes" if english else "так"
        if score * 2 < -len(dealt):
            return "rather no" if english else "радше ні"
        return "maybe, but not right away" if english else "можливо, але не одразу"

    def spoken_note(self, hit: DealtCard, *, english: bool) -> str:
        """A short spoken note from this card's own meaning and step."""
        note = spoken_note(hit.key, hit.reversed)
        if note is not None:
            return note.render(english=english)
        card = self.card_for(hit)
        meaning = "" if card is None else self.meaning(card, hit, english=english)
        cue = SPREAD_CUES.get(hit.key)
        if cue is None:
            return meaning
        step = self._step(hit, cue, english=english)
        nudge = f"{_capital(step)}."
        return f"{meaning} {nudge}".strip()

    def _one_card_summary(self, hit: DealtCard, *, english: bool) -> str:
        """One-card reading: a spoken note, with no catalog labels."""
        return escape(self.spoken_note(hit, english=english))

    def _three_card_synthesis(
        self,
        dealt: tuple[DealtCard, ...],
        *,
        english: bool,
        advice: bool,
        voice: _Voice,
    ) -> str:
        """Read Past / Now / Next together from the dealt cards: their names,
        how their motifs and sides relate, how many lie reversed, and the next step."""
        lead = "The spread:" if english else "Разом:"
        cues = [SPREAD_CUES.get(hit.key) for hit in dealt]
        cards = [self.card_for(hit) for hit in dealt]
        if len(dealt) != 3 or any(cue is None for cue in cues) or any(card is None for card in cards):
            return f"<b>{escape(lead)}</b>"
        titles = [
            (card.title_en if english else card.title_uk) for card in cards if card is not None
        ]
        chain = " → ".join(titles) + "."
        theme = self._theme(dealt, [cue.motif for cue in cues if cue is not None], english=english)
        orientation = self._orientation(dealt, titles, english=english, voice=voice)
        parts = [chain, theme, orientation]
        if advice:
            step = self._step(dealt[2], cues[2], english=english)  # type: ignore[arg-type]
            parts.append(f"Next step: {step}." if english else f"Наступний крок: {step}.")
        body = " ".join(part for part in parts if part)
        return f"<b>{escape(lead)}</b> {escape(body)}"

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
        dealt: tuple[DealtCard, ...],
        motifs: list[str],
        *,
        english: bool,
    ) -> str:
        """One sentence whose shape follows how the three motifs and their sides relate.

        The same motif on a different side is a change («турбота тримає минуле,
        а зараз хитається»), never «ще тримає».
        """
        past, now, nxt = motifs
        up = [not hit.reversed for hit in dealt]
        labels = MOTIF_EN if english else MOTIF_UK
        p, n, x = (labels.get(motif, motif) for motif in (past, now, nxt))
        # Motif labels are nominative, so every slot here is a subject; present tense
        # keeps the verbs free of gender agreement.
        if english:
            return self._theme_en(past, now, nxt, up, p, n, x)
        if past == now == nxt:
            if len(set(up)) == 1:
                return f"Усі три карти про одне: {p} тягнеться крізь увесь розклад."
            return (
                f"Усі три карти про одне: {p} тягнеться крізь увесь розклад, "
                "але не рівно — десь тримає, а десь хитається."
            )
        if past == now:
            tail = f"далі на зміну приходить {x}."
            if up[0] and up[1]:
                return f"{_capital(p)} ще тримає і минуле, і теперішнє, а {tail}"
            if not up[0] and not up[1]:
                return f"{_capital(p)} хитається і в минулому, і зараз, а {tail}"
            if up[0]:
                return f"{_capital(p)} тримає минуле, а зараз хитається; {tail}"
            return f"{_capital(p)} зараз відновлюється після хиткого минулого; {tail}"
        if now == nxt:
            if up[1] == up[2]:
                return f"{_capital(p)} лишається позаду: тепер і далі головне — {n}."
            if up[1]:
                return f"{_capital(p)} лишається позаду; {n} тримає зараз, а далі хитається."
            return f"{_capital(p)} лишається позаду; {n} зараз хитається, а далі знову тримає."
        if past == nxt:
            back = f"{_capital(n)} зараз — лише перепочинок: {p} з минулого повертається далі"
            return f"{back}." if up[0] == up[2] else f"{back}, але вже інакше."
        return f"{_capital(p)} і {n} тягнуть у різні боки, а далі чекає {x}."

    def _theme_en(
        self,
        past: str,
        now: str,
        nxt: str,
        up: list[bool],
        p: str,
        n: str,
        x: str,
    ) -> str:
        if past == now == nxt:
            if len(set(up)) == 1:
                return f"All three cards speak of one thing: {p} runs through the whole spread."
            return (
                f"All three cards speak of one thing: {p} runs through the whole spread, "
                "holding in one place and wavering in another."
            )
        if past == now:
            if up[0] and up[1]:
                return f"{_capital(p)} still holds both the past and the present, and {x} comes next."
            if not up[0] and not up[1]:
                return f"{_capital(p)} wavers in both the past and the present, and {x} comes next."
            if up[0]:
                return f"{_capital(p)} held the past but wavers now, and {x} comes next."
            return f"{_capital(p)} steadies now after a shaky past, and {x} comes next."
        if now == nxt:
            if up[1] == up[2]:
                return f"{_capital(p)} stays behind; from now on {n} leads."
            if up[1]:
                return f"{_capital(p)} stays behind; {n} holds now but wavers ahead."
            return f"{_capital(p)} stays behind; {n} wavers now but steadies ahead."
        if past == nxt:
            back = f"{_capital(n)} is only a breather: {p} from the past returns ahead"
            return f"{back}." if up[0] == up[2] else f"{back}, but changed."
        return f"{_capital(p)} and {n} pull in different directions, and {x} waits ahead."

    def _orientation(
        self,
        dealt: tuple[DealtCard, ...],
        titles: list[str],
        *,
        english: bool,
        voice: _Voice,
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
            return voice.two_reversed_en if english else voice.two_reversed_uk
        if english:
            return "All three cards lie reversed: better to slow down than to push."
        return "Усі три карти перевернуті: зараз краще пригальмувати, ніж тиснути."
