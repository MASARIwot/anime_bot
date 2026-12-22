"""Synopsis translation on the translate model."""

from __future__ import annotations

import logging
from typing import Protocol

from pydantic import BaseModel
from pydantic_ai import Agent

from yuko.integrations.models import ModelClient, ModelRole

logger = logging.getLogger(__name__)

_PROMPT = (
    "Translate the user's text to Ukrainian. Keep anime titles and proper nouns unchanged. "
    "Return only the translation."
)


class TranslateOutput(BaseModel):
    text: str = ""


class Translator(Protocol):
    async def translate(self, text: str, language: str = "uk") -> str: ...


class PassthroughTranslator:
    async def translate(self, text: str, language: str = "uk") -> str:
        return text


class PydanticTranslateAgent:
    def __init__(self, models: ModelClient) -> None:
        self._models = models
        self._agent = Agent(output_type=TranslateOutput, instructions=_PROMPT)

    async def translate(self, text: str, language: str = "uk") -> str:
        if language != "uk" or not (text or "").strip():
            return text
        try:
            result = await self._models.run(
                self._agent,
                text,
                role=ModelRole.TRANSLATE,
            )
        except Exception:
            logger.warning("Translation failed")
            return text
        translated = (result.output.text or "").strip()
        return translated or text
