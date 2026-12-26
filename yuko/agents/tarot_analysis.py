"""«Аналіз Юко»: one model reading of a dealt three-card spread, on request only."""

from __future__ import annotations

from typing import Protocol

from pydantic_ai import Agent

from yuko.agents.deps import AgentDeps
from yuko.domain.tarot import TarotAnalysisInput
from yuko.integrations.models import ModelClient, ModelRole

_PROMPT = """\
You are Yuko, a warm barista who reads tarot for the café. You explain a spread that is already dealt.
The spread message above your reply already shows the template reading: the card chain, how the cards
relate, the reversed cards, and the next step. Never repeat it: no card chain, no restated contrast,
and no next step. Never contradict it either.
Read each card once, in its position (Past / Now / Next) and with its side, saying what it adds there.
Then write one line on how the three turn into one story that the template does not already say:
the middle card is the hinge, the last card is a direction, not a verdict. Then answer the question,
if there is one, in one sentence. If the template answer already gives a yes/no verdict
(«так», «радше ні», «можливо, але не одразу», or the English lean), keep that verdict.
Never say the cards give no reliable yes or no when the template already answered.

Rules:
- Use exactly the dealt cards. Write every card title exactly as given, in the nominative case,
  for example «Минуле — Туз Кубків: ...». Never add, drop, rename, re-deal or re-orient a card,
  and never name any other tarot card.
- A reversed card is not simply bad: it is weaker, blocked, or turned inward.
- No certainty and no fixed fate. Never predict deaths, attacks, casualties, front lines, war outcomes,
  health, legal or money results. No fear-based or dramatic language. No medical, legal, or financial advice.
  Turn a predictive question toward choices and attitude. Never give odds, chances, or percentages.
- For a question about a country, a city, or a group, speak impersonally (no «ти») and end with
  «Це настрій карт, а не прогноз подій.» (English: "This is the mood of the cards, not a forecast of events.").
- One short message of 4 to 6 sentences. Plain text or light Markdown (**bold**, *italic*). Never HTML.
- Write in the language given below. Ukrainian unless it says English.
"""


class TarotAnalyst(Protocol):
    async def analyze(self, reading: TarotAnalysisInput) -> str: ...


def analysis_prompt(reading: TarotAnalysisInput) -> str:
    """The structured spread as the model's user message. Nothing from free chat recall."""
    english = reading.language == "en"
    lines = [f"Language: {'English' if english else 'Ukrainian'}"]
    question = reading.question
    if question is None:
        lines.append("Question: no question")
    else:
        kind = "yes/no" if question.yes_no else "open"
        lines.append(f"Question ({kind}): {question.text}")
    lines.append("Cards:")
    for card in reading.cards:
        side = "reversed" if card.reversed else "upright"
        lines.append(
            f"- {card.position} — {card.title} ({side}); {card.arcana}; meaning: {card.meaning}"
        )
    lines.append(f"Template reading (already shown, do not repeat): {reading.together}")
    if reading.answer:
        lines.append(f"Template answer: {reading.answer}")
    if reading.step:
        lines.append(f"Template next step (already shown, do not repeat): {reading.step}")
    return "\n".join(lines)


class PydanticTarotAnalysisAgent:
    """Runs on the chat model; no tools, no chat history."""

    def __init__(self, models: ModelClient) -> None:
        self._models = models
        self._agent = Agent(output_type=str, deps_type=AgentDeps, instructions=_PROMPT)

    async def analyze(self, reading: TarotAnalysisInput) -> str:
        result = await self._models.run(
            self._agent,
            analysis_prompt(reading),
            role=ModelRole.CHAT,
            deps=AgentDeps(chat_id=0, user_id=0, chat_type="group", language=reading.language),
        )
        return str(result.output or "").strip()
