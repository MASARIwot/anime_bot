"""Reply agent on the chat model. Tools are not registered."""

from __future__ import annotations

from typing import Protocol

from pydantic_ai import Agent, BinaryContent

from yuko.agents.deps import AgentDeps
from yuko.agents.outputs import ReplyOutput
from yuko.domain.turn import RememberCandidate, ReplyDraft
from yuko.integrations.models import ModelClient, ModelRole


class ReplyGenerator(Protocol):
    async def generate(
        self,
        *,
        system: str,
        user_text: str,
        deps: AgentDeps,
        images: tuple[bytes, ...] = (),
        image_mime: str = "image/jpeg",
    ) -> ReplyDraft: ...


def _draft(output: ReplyOutput) -> ReplyDraft:
    remember = tuple(
        RememberCandidate(key=item.key, value=item.value, sensitivity=item.sensitivity)
        for item in output.remember
        if item.key and item.value
    )
    language = output.language if output.language in {"uk", "en"} else "uk"
    return ReplyDraft(
        text=output.text or "",
        sticker=output.sticker,
        remember=remember,
        anime_image=output.anime_image,
        language=language,
    )


class PydanticReplyAgent:
    def __init__(self, models: ModelClient) -> None:
        self._models = models
        self._agent = Agent(output_type=ReplyOutput, deps_type=AgentDeps)

    async def generate(
        self,
        *,
        system: str,
        user_text: str,
        deps: AgentDeps,
        images: tuple[bytes, ...] = (),
        image_mime: str = "image/jpeg",
    ) -> ReplyDraft:
        prompt: str | list[object]
        if images:
            parts: list[object] = [user_text]
            for image in images:
                parts.append(BinaryContent(data=image, media_type=image_mime or "image/jpeg"))
            prompt = parts
        else:
            prompt = user_text
        result = await self._agent.run(
            prompt,
            model=self._models.model_for(ModelRole.CHAT),
            deps=deps,
            instructions=system,
        )
        return _draft(result.output)
