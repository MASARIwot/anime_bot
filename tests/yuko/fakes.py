"""Stub agents and lookups. Tests never call OpenAI."""

from __future__ import annotations

from yuko.agents.deps import AgentDeps
from yuko.agents.intent import IntentResult
from yuko.domain.poll import PollDraft, normalize_draft
from yuko.domain.turn import RememberCandidate, ReplyDraft


class FakeVibe:
    def __init__(self, vibe: str = "chill") -> None:
        self.vibe = vibe
        self.calls = 0

    async def classify(self, *, text: str, context: str, deps: AgentDeps) -> str:
        self.calls += 1
        return self.vibe


class FakeIntent:
    def __init__(
        self,
        intent: str = "none",
        query: str | None = None,
        *,
        ambiguous: bool = False,
    ) -> None:
        self.intent = intent
        self.query = query
        self.ambiguous = ambiguous
        self.calls = 0

    async def classify(self, *, text: str, context: str, deps: AgentDeps) -> IntentResult:
        self.calls += 1
        return IntentResult(intent=self.intent, query=self.query, ambiguous=self.ambiguous)


class FakeReply:
    def __init__(self, draft: ReplyDraft | None = None, error: Exception | None = None) -> None:
        self.draft = draft or ReplyDraft(text="Привіт, я тут.", language="uk")
        self.error = error
        self.calls = 0
        self.last_user_text = ""
        self.last_system = ""
        self.last_images: tuple = ()
        self.last_image_mime = None
        self.last_deps: AgentDeps | None = None

    async def generate(self, **kwargs) -> ReplyDraft:
        self.calls += 1
        self.last_user_text = str(kwargs.get("user_text") or "")
        self.last_system = str(kwargs.get("system") or "")
        self.last_images = tuple(kwargs.get("images") or ())
        self.last_image_mime = kwargs.get("image_mime")
        deps = kwargs.get("deps")
        self.last_deps = deps if isinstance(deps, AgentDeps) else None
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
    def __init__(self, *, miss: bool = False, hits: dict[str, dict] | None = None) -> None:
        self.miss = miss
        self.hits = hits or {}
        self.search_calls: list[str] = []

    async def search(self, query: str) -> dict | None:
        self.search_calls.append(query)
        if self.miss:
            return None
        if query in self.hits:
            return self.hits[query]
        return {
            "mal_id": 1,
            "title": query,
            "score": 8,
            "status": "Finished",
            "synopsis": "synopsis",
            "url": "https://example.test",
            "image_url": "https://example.test/poster.jpg",
            "trailer_url": None,
            "source": "fake",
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
                "source": "fake",
            }
        ][:limit]

    async def search_many(self, query: str, limit: int = 5) -> list[dict]:
        hit = await self.search(query)
        return [hit] if hit else []


class FakeFailingAnime:
    """Primary that always misses — used to exercise FallbackAnimeLookup."""

    def __init__(self) -> None:
        self.search_calls = 0
        self.airing_calls = 0

    async def search(self, query: str) -> dict | None:
        self.search_calls += 1
        return None

    async def currently_airing(self, limit: int = 8) -> list[dict]:
        self.airing_calls += 1
        return []

    async def search_many(self, query: str, limit: int = 5) -> list[dict]:
        self.search_calls += 1
        return []


class FakeGenshinCatalog:
    franchise_id = "genshin"
    display_name = "Genshin Impact"

    def __init__(self, entry=None, *, miss: bool = False) -> None:
        from yuko.domain.franchise import CatalogEntry

        self.miss = miss
        self.calls: list[str] = []
        self.entry = entry or CatalogEntry(
            franchise_id="genshin",
            kind="character",
            entity_id="albedo",
            name="Albedo",
            summary="Chief Alchemist of the Knights of Favonius.",
            image_url="https://example.test/albedo.png",
            source_url="https://example.test/characters/albedo",
            attributes={"Element": "Geo", "Weapon": "Sword", "Nation": "Mondstadt"},
        )

    def matches(self, text: str) -> bool:
        # Mirror real GenshinCatalogClient: franchise cues only, not bare character names.
        lower = (text or "").lower()
        return "genshin" in lower or "геншин" in lower or "геншін" in lower

    async def search(self, query: str, *, kinds=None):
        self.calls.append(query)
        if self.miss:
            return None
        needle = (query or "").strip().lower()
        name = (self.entry.name or "").strip().lower()
        aliases = {name, "альбедо"} if name == "albedo" else {name}
        # Avoid stealing anime poster asks (e.g. Frieren) when this fake is the default catalog.
        if needle and not any(
            needle == alias or needle in alias or alias in needle for alias in aliases if alias
        ):
            return None
        return self.entry

    async def get(self, kind: str, entity_id: str):
        if self.miss:
            return None
        return self.entry

    def format_context(self, entry, *, as_of: str | None = None) -> str:
        stamp = f", {as_of}" if as_of else ""
        return (
            f"[Live Genshin Impact (character) data{stamp}]\n"
            f"Kind: {entry.kind}\n"
            f"Name: {entry.name}\n"
            f"Element: {entry.attribute('Element')}\n"
            f"Summary: {entry.summary}"
        )

    def vision_hint(self, *, as_of: str | None = None) -> str:
        stamp = f", {as_of}" if as_of else ""
        return f"[User is discussing Genshin Impact while sharing media{stamp}.]"


class FakeTranslator:
    def __init__(self) -> None:
        self.calls = 0

    async def translate(self, text: str, language: str = "uk") -> str:
        self.calls += 1
        if language != "uk":
            return text
        return f"переклад: {text}"


class FakeSteam:
    def __init__(self, game=None, *, miss: bool = False, hits: dict | None = None) -> None:
        from yuko.domain.steam import SteamGame

        self.miss = miss
        self.hits = hits or {}
        self.calls: list[str] = []
        self.game = game or SteamGame(
            app_id=1145360,
            name="Hades",
            price="128 грн",
            platforms=("Windows", "Mac"),
            summary="Defy the god of the dead.",
            image_url="https://cdn.example.test/hades-header.jpg",
            source_url="https://store.steampowered.com/app/1145360",
        )

    async def search(self, query: str, *, language: str = "uk"):
        self.calls.append(query)
        if self.miss:
            return None
        needle = (query or "").strip().lower()
        if needle in self.hits:
            return self.hits[needle]
        name = (self.game.name or "").strip().lower()
        aliases = {name, "hades", "хадес"} if name == "hades" else {name}
        if needle and not any(
            needle == alias or needle in alias or alias in needle for alias in aliases if alias
        ):
            return None
        return self.game

    def format_context(self, game, *, as_of: str | None = None, language: str = "uk") -> str:
        stamp = f", {as_of}" if as_of else ""
        platforms = ", ".join(game.platforms)
        if language == "en":
            return (
                f"[Live Steam store data{stamp}]\n"
                f"Name: {game.name}\n"
                f"Price: {game.price}\n"
                f"Platforms: {platforms}\n"
                f"Description: {game.summary}\n"
                f"Image: {game.image_url}"
            )
        return (
            f"[Живі дані Steam{stamp}]\n"
            f"Назва: {game.name}\n"
            f"Ціна: {game.price}\n"
            f"Платформи: {platforms}\n"
            f"Опис: {game.summary}\n"
            f"Зображення: {game.image_url}"
        )

    def miss_context(self, query: str, *, as_of: str | None = None, language: str = "uk") -> str:
        if language == "en":
            return (
                f"[Steam store lookup for {query!r} returned nothing. "
                "Say you could not find that game on Steam. Do not invent price or facts.]"
            )
        return (
            f"[Пошук у Steam за {query!r} нічого не дав. "
            "Скажи чесно, що такої гри в Steam не знайшла. Не вигадуй ціну чи факти.]"
        )


class FakeSteamNewsSource:
    """In-memory official Steam news. Tests never hit the store RSS."""

    def __init__(
        self,
        feeds: dict[int, tuple] | None = None,
        *,
        empty: bool = False,
        english_only: bool = False,
    ) -> None:
        from datetime import datetime, timezone

        from yuko.domain.steam import SteamNewsItem

        self.empty = empty
        self.english_only = english_only
        self.app_calls: list[tuple[int, str]] = []
        self.seed_calls: list[str] = []
        stamp = datetime(2026, 12, 15, 1, 6, 39, tzinfo=timezone.utc)
        default_hades = (
            SteamNewsItem(
                app_id=1145360,
                game_name="Hades",
                title="See the Hades Art Exhibition!",
                published_at=stamp,
                date_label="15 December 2026",
                blurb="Gallery Nucleus is showing Hades art.",
                url="https://store.steampowered.com/news/app/1145360/view/1",
            ),
        )
        default_witcher = (
            SteamNewsItem(
                app_id=292030,
                game_name="Відьмак 3",
                title="Патч 5.02 для «Відьмак 3» вже доступний!",
                published_at=datetime(2026, 11, 26, 13, 5, 54, tzinfo=timezone.utc),
                date_label="26 листопада 2026",
                blurb="Оновлення вже доступне.",
                url="https://store.steampowered.com/news/app/292030/view/2",
            ),
        )
        self.feeds = feeds if feeds is not None else {1145360: default_hades, 292030: default_witcher}

    async def news_for_app(
        self,
        app_id: int,
        *,
        language: str = "uk",
        game_name: str = "",
        limit: int = 5,
    ):
        from yuko.domain.steam import SteamNewsFeed, SteamNewsItem

        self.app_calls.append((app_id, language))
        if self.empty:
            return SteamNewsFeed(items=(), language=language, app_id=app_id, game_name=game_name)
        raw = self.feeds.get(app_id, ())
        items = []
        for item in raw[:limit]:
            items.append(
                SteamNewsItem(
                    app_id=item.app_id,
                    game_name=game_name or item.game_name,
                    title=item.title,
                    published_at=item.published_at,
                    date_label=item.date_label,
                    blurb=item.blurb,
                    url=item.url,
                )
            )
        packed = tuple(items)
        english_only = self.english_only or (
            language != "en" and packed and all("See the Hades" in item.title or item.title.isascii() for item in packed)
        )
        return SteamNewsFeed(
            items=packed,
            language=language,
            app_id=app_id,
            game_name=game_name,
            english_only=bool(english_only and packed),
        )

    async def seed_board(self, *, language: str = "uk", limit: int = 5, seeds=None):
        from yuko.domain.steam import STEAM_NEWS_SEEDS, SteamNewsFeed
        from yuko.integrations.steam_news import merge_news_items

        self.seed_calls.append(language)
        chosen = seeds or STEAM_NEWS_SEEDS
        groups = []
        for seed in chosen:
            feed = await self.news_for_app(
                seed.app_id,
                language=language,
                game_name=seed.name_for(language),
                limit=3,
            )
            groups.append(feed.items)
        merged = merge_news_items(tuple(groups), limit=limit)
        english_only = language != "en" and bool(merged) and all(
            item.title.isascii() for item in merged
        )
        return SteamNewsFeed(
            items=merged,
            language=language,
            english_only=english_only or self.english_only,
        )


class FakeWeb:
    def __init__(self, *, miss: bool = False) -> None:
        self.miss = miss
        self.context_calls: list[str] = []

    async def results(self, query: str, limit: int = 5) -> list[dict[str, str]]:
        if self.miss:
            return []
        return [{"title": "Result", "snippet": query, "url": "https://example.test"}]

    async def context(self, query: str, limit: int = 4) -> str:
        self.context_calls.append(query)
        if self.miss:
            return "[Web search found no clear results]"
        return f"[Live web results for: {query}]\n1. Result\n{query}\nSource: https://example.test"


class FakePollDrafter:
    def __init__(self, draft: PollDraft | None = None) -> None:
        self.draft_value = draft
        self.calls = 0
        self.last_context = ""
        self.last_ask = ""
        self.last_correction: str | None = None

    async def draft(
        self,
        *,
        ask: str,
        context: str,
        language: str,
        deps: AgentDeps,
        correction: str | None = None,
        current: PollDraft | None = None,
    ) -> PollDraft | None:
        self.calls += 1
        self.last_context = context
        self.last_ask = ask
        self.last_correction = correction
        if self.draft_value is not None and not correction:
            return self.draft_value
        ask_blob = (ask or "").casefold()
        if not correction and ("геншин" in ask_blob or "genshin" in ask_blob):
            if language == "en":
                return PollDraft(
                    question="Which Genshin Impact character is better?",
                    options=("Raiden", "Furina", "Hu Tao", "Nahida"),
                    language="en",
                )
            return PollDraft(
                question="Хто з персонажів Genshin Impact краще?",
                options=("Райден", "Фуріна", "Ху Тао", "Нахіда"),
                language="uk",
            )
        if not correction and ("примарх" in ask_blob or "primarch" in ask_blob):
            if language == "en":
                return PollDraft(
                    question="Which Primarch is better?",
                    options=("Guilliman", "Magnus", "Angron", "Mortarion"),
                    language="en",
                )
            return PollDraft(
                question="Хто з Примархів краще?",
                options=("Гілліман", "Магнус", "Ангрон", "Мортаріон"),
                language="uk",
            )
        options: list[str] = []
        for title in ("Frieren", "Аптекарка", "Dungeon Meshi", "лате", "какао"):
            if title.casefold() in (context + " " + (correction or "")).casefold():
                options.append(title)
        if correction and current is not None and not options:
            parsed = normalize_draft(current.question, current.options, language=language)
            return parsed
        question = "Що дивимось сьогодні?" if language != "en" else "What are we watching today?"
        if correction:
            first_line = next((line.strip() for line in correction.splitlines() if line.strip()), "")
            if first_line:
                question = first_line
        elif "кав" in (context + ask).casefold() or "лат" in (context + ask).casefold():
            question = "Що беремо?" if language != "en" else "What should we get?"
        # Leave labels such as «Питання:» on the question so PollService.normalize_draft can strip them.
        return PollDraft(
            question=question,
            options=tuple(options or ["Так", "Ні"]),
            language=language if language in {"uk", "en"} else "uk",
        )


class FakePollClient:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_poll(
        self,
        *,
        chat_id: int,
        question: str,
        options: tuple[str, ...],
        thread_id: int = 0,
        is_anonymous: bool = False,
        reply_to_message_id: int | None = None,
    ) -> int:
        self.sent.append(
            {
                "chat_id": chat_id,
                "question": question,
                "options": options,
                "thread_id": thread_id,
                "is_anonymous": is_anonymous,
                "reply_to_message_id": reply_to_message_id,
            }
        )
        return 900 + len(self.sent)


def ordinary_fact(key: str = "usual_drink", value: str = "матча") -> RememberCandidate:
    return RememberCandidate(key=key, value=value, sensitivity="ordinary")
