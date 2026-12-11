"""Stub agents and lookups. Tests never call OpenAI."""

from __future__ import annotations

from yuko.agents.deps import AgentDeps
from yuko.agents.intent import IntentResult
from yuko.domain.turn import RememberCandidate, ReplyDraft


class FakeVibe:
    def __init__(self, vibe: str = "chill") -> None:
        self.vibe = vibe
        self.calls = 0

    async def classify(self, *, text: str, context: str, deps: AgentDeps) -> str:
        self.calls += 1
        return self.vibe


class FakeIntent:
    def __init__(self, intent: str = "none", query: str | None = None) -> None:
        self.intent = intent
        self.query = query
        self.calls = 0

    async def classify(self, *, text: str, context: str, deps: AgentDeps) -> IntentResult:
        self.calls += 1
        return IntentResult(intent=self.intent, query=self.query)


class FakeReply:
    def __init__(self, draft: ReplyDraft | None = None, error: Exception | None = None) -> None:
        self.draft = draft or ReplyDraft(text="Привіт, я тут.", language="uk")
        self.error = error
        self.calls = 0
        self.last_user_text = ""
        self.last_images: tuple = ()
        self.last_image_mime = None

    async def generate(self, **kwargs) -> ReplyDraft:
        self.calls += 1
        self.last_user_text = str(kwargs.get("user_text") or "")
        self.last_images = tuple(kwargs.get("images") or ())
        self.last_image_mime = kwargs.get("image_mime")
        if self.error:
            raise self.error
        return self.draft


class FakeSensitivity:
    def __init__(self, value: str = "ordinary") -> None:
        self.value = value

    async def classify(self, *, key: str, value: str, deps: AgentDeps) -> str:
        return self.value


class FakeEmbedder:
    def __init__(self) -> None:
        self.calls = 0

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        return [[1.0, 0.0, 0.0] for _ in texts]


class FakeAnime:
    async def search(self, query: str) -> dict | None:
        return {
            "title": query,
            "score": 8,
            "status": "Finished",
            "synopsis": "synopsis",
            "url": "https://example.test",
            "image_url": "https://example.test/poster.jpg",
            "trailer_url": None,
        }

    async def currently_airing(self, limit: int = 8) -> list[dict]:
        return [
            {
                "mal_id": 52991,
                "title": "Frieren",
                "score": 9,
                "synopsis": "An elf mage travels after the quest.",
                "image_url": "https://example.test/frieren.jpg",
                "trailer_url": "https://example.test/trailer",
            }
        ][:limit]


class FakeTranslator:
    def __init__(self) -> None:
        self.calls = 0

    async def translate(self, text: str, language: str = "uk") -> str:
        self.calls += 1
        if language != "uk":
            return text
        return f"переклад: {text}"


class FakeWeb:
    async def results(self, query: str, limit: int = 5) -> list[dict[str, str]]:
        return [{"title": "Result", "snippet": query, "url": "https://example.test"}]

    async def context(self, query: str, limit: int = 4) -> str:
        return f"[Live web results for: {query}]"


def ordinary_fact(key: str = "usual_drink", value: str = "матча") -> RememberCandidate:
    return RememberCandidate(key=key, value=value, sensitivity="ordinary")
