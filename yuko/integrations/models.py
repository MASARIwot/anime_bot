"""One OpenAI client and model router for PydanticAI agents."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from enum import StrEnum
from typing import Any, Literal, Protocol, TypeVar

from openai import AsyncOpenAI
from pydantic_ai import Agent
from pydantic_ai.agent import AgentRunResult
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIChatModelSettings
from pydantic_ai.providers.openai import OpenAIProvider

from yuko.settings import ConfigLoader

OutputT = TypeVar("OutputT")

# Luna (and other GPT-6 reasoning models) default to medium effort. Chat Completions
# function calling — including PydanticAI structured outputs — requires effort none
# on GPT-6 Luna. Keep chat, classify, and translate on that light setting.
DEFAULT_CHAT_REASONING_EFFORT: Literal["none", "low"] = "none"
CHAT_MODEL_SETTINGS = OpenAIChatModelSettings(
    openai_reasoning_effort=DEFAULT_CHAT_REASONING_EFFORT
)


class ModelRole(StrEnum):
    CHAT = "chat"
    CLASSIFY = "classify"
    TRANSLATE = "translate"
    EMBEDDING = "embedding"


class ModelClientBoundary(Protocol):
    def model_name_for(self, role: str, model_name: str | None = None) -> str: ...

    def model_for(self, role: str, model_name: str | None = None) -> Any: ...

    async def embed(
        self, texts: Sequence[str], model_name: str | None = None
    ) -> list[list[float]]: ...


class ModelClient:
    """Owns OpenAI credentials and builds the PydanticAI model for a role.

    Agents call ``client.run(agent, prompt, role=role, deps=...)`` so every run
    shares the client timeout, retry cap, and agent deadline from settings.
    The model name is chosen per call, so a stronger chat model or a cheaper
    classify model is a settings change.
    """

    def __init__(
        self,
        config: ConfigLoader,
        *,
        provider: OpenAIProvider | None = None,
        openai_client: AsyncOpenAI | None = None,
    ) -> None:
        self._config = config
        self._openai = openai_client or AsyncOpenAI(
            api_key=config.openai_api_key,
            timeout=config.model_timeout_seconds,
            max_retries=config.model_max_retries,
        )
        self._provider = provider or OpenAIProvider(openai_client=self._openai)
        self._deadline = config.agent_deadline_seconds
        self._models: dict[str, OpenAIChatModel] = {}

    @property
    def deadline_seconds(self) -> float:
        return self._deadline

    async def run(
        self,
        agent: Agent[Any, OutputT],
        prompt: Any,
        *,
        role: str,
        model_name: str | None = None,
        **kwargs: Any,
    ) -> AgentRunResult[OutputT]:
        """Run ``agent`` on the model for ``role`` within the agent deadline.

        Raises ``TimeoutError`` when the whole run (retries and tool calls included)
        outlives the deadline; callers already degrade on any exception.
        """
        async with asyncio.timeout(self._deadline):
            return await agent.run(prompt, model=self.model_for(role, model_name), **kwargs)

    def model_name_for(self, role: str, model_name: str | None = None) -> str:
        if model_name:
            return model_name
        if role == ModelRole.CHAT:
            return self._config.chat_model
        if role == ModelRole.CLASSIFY:
            return self._config.classify_model or self._config.chat_model
        if role == ModelRole.TRANSLATE:
            return (
                self._config.translate_model
                or self._config.classify_model
                or self._config.chat_model
            )
        if role == ModelRole.EMBEDDING:
            return self._config.embedding_model
        raise ValueError(f"unknown model role: {role}")

    def model_for(self, role: str, model_name: str | None = None) -> OpenAIChatModel:
        if role == ModelRole.EMBEDDING and model_name is None:
            raise ValueError("embedding calls use embed(), not a chat model")
        name = self.model_name_for(role, model_name)
        # Chat, classify, and translate all use GPT-6 Luna with reasoning effort none.
        cache_key = name
        cached = self._models.get(cache_key)
        if cached is None:
            cached = OpenAIChatModel(name, provider=self._provider, settings=CHAT_MODEL_SETTINGS)
            self._models[cache_key] = cached
        return cached

    async def embed(
        self, texts: Sequence[str], model_name: str | None = None
    ) -> list[list[float]]:
        async with asyncio.timeout(self._deadline):
            response = await self._openai.embeddings.create(
                model=model_name or self.model_name_for(ModelRole.EMBEDDING),
                input=list(texts),
            )
        return [list(item.embedding) for item in response.data]

    async def aclose(self) -> None:
        await self._openai.close()
