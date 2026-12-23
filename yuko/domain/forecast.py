"""Numeric odds for real-world outcomes. Tarot reads a mood, never a probability. Pure, no I/O."""

from __future__ import annotations

import re

_APOSTROPHES = "'’ʼ"


def _words(*stems: str) -> re.Pattern[str]:
    """Whole words; ``~`` ends a stem that takes any ending, apostrophes included («перемир'я»)."""
    tail = rf"[\w{_APOSTROPHES}]*"
    body = "|".join(stem.replace("~", tail) for stem in stems)
    return re.compile(
        rf"(?<![\w{_APOSTROPHES}])(?:{body})(?![\w{_APOSTROPHES}])", re.IGNORECASE
    )


_ODDS_ASK = _words(
    "вірогідн~", "ймовірн~", "імовірн~", "відсот~", "шанс~",
    "probabilit~", "probable", "likelihood", "odds", "percent~", "chances?",
)
# «50%», «25 відсотків», "30 percent": a number given as a share of outcomes.
_PERCENT = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:%|відсот\w*|percent\b|per\s+cent\b)",
    re.IGNORECASE,
)
# War and similar real-world outcomes nobody may put odds on. Country names stay
# out: «українською» or an anime's share of a season are not forecasts.
_REAL_WORLD = _words(
    "війн~", "воєн~", "фронт~", "контрнаступ~", "перемир~", "обстріл~", "окупац~",
    "мобіліз~", "ескалац~", "загостренн~", "капітуляц~", "ракетн~", "вибор(?:и|ів|ах|ам)",
    "wars?", "warfare", "frontline~", "offensive", "ceasefire", "truce", "invasion", "shelling",
    "escalation", "occupation", "mobili[sz]ation", "elections?",
)


def asks_for_odds(text: str) -> bool:
    """«розкидай по вірогідностям», «які шанси», "what are the odds"."""
    return bool(_ODDS_ASK.search(text or ""))


def gives_percentages(text: str) -> bool:
    return bool(_PERCENT.search(text or ""))


def names_real_world_outcome(text: str) -> bool:
    return bool(_REAL_WORLD.search(text or ""))


class ForecastOddsPolicy:
    """Decide when a reply puts invented odds on an outcome nobody can know.

    A reply is blocked when it gives percentages and either side talks about a
    war or a similar real-world outcome, or when the asker wants odds from a
    tarot spread: the cards read a mood, never a probability.
    """

    def blocks(self, *, ask: str, reply: str, tarot_context: bool = False) -> bool:
        if not gives_percentages(reply):
            return False
        if names_real_world_outcome(ask) or names_real_world_outcome(reply):
            return True
        return tarot_context and asks_for_odds(ask)
