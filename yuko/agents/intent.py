"""Intent classification on the classify model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from pydantic_ai import Agent

from yuko.agents.deps import AgentDeps
from yuko.agents.outputs import IntentOutput
from yuko.integrations.models import ModelClient, ModelRole

_PROMPT = """\
Classify the latest message in Ukrainian or English.
Use recent context to resolve follow-ups.
intent is one of:
- anime_airing: asking what is currently airing
- anime_search: asking about a specific anime. If the person used English or romaji, query is that title. If the person used a Ukrainian title and you know the English or romaji title, query is the English or romaji title, because Mikai matches those too and the card still comes back in Ukrainian. If you do not know the English or romaji title, keep the Ukrainian title as named.
- anime_team: asking about the primary Ukrainian dubbing team Melvoice / Melodic Voice, its releases, latest episodes, or its dubbing progress; query is an anime title named in the same message, otherwise empty
- game_search: asking about a game franchise entity (character, unit, weapon, …) when the franchise is clear (e.g. Genshin Impact, Warhammer 40k, Honkai: Star Rail); query is the English entity name
- steam_search: asking about a Steam / PC game title, price, platforms, or store page; query is the game name (English when you know it)
- steam_news: asking for Steam news, what is new in games, or news about a named Steam game; query is the game name, or empty for the general Steam news board
- stock: asking for an anime or game stock price, a ticker close, the MVS-Index, or the daily stock digest; query is the ticker, "index", "digest", or empty for the mixed price list
- entity_lookup: asking “tell me about X” / “розкажи про X” / “хто такий X” when it is unclear whether X is a game character, anime title, Steam game, or something else; query is the subject name
- web_search: asking to search, find news, or get current info not about one anime title or game entity. A follow-up «Погугли» / “google it” is web_search; query is the recent topic, not the word погугли. «погугли» stays web_search even for an anime title. «знайди» plus a named anime title and «аніме» / anime is anime_search, not web_search. News, where to watch, similar titles, recommendations, language, genre, and other broader «знайди» asks stay web_search. A generic find such as «знайди хороше аніме» or «знайди аніме українською» is web_search, not a title. The anime_search query must be a title named in this message; do not reuse a previous title unless this message names it.
- watch_create: asking to watch, follow, or periodically check a subject later
- poll_create: asking to make a poll, vote, or опитування; query is empty unless they named the topic
- none: casual chat, coffee, opinions, named catalog menus (tarot cards, Genshin, Primarchs), and tarot spreads / card deals
Set ambiguous when the subject is unclear.
Prefer entity_lookup over anime_search or game_search when the user only names a person/thing without saying anime or a game franchise.
Use steam_search when the user names Steam, стім, or asks about a PC/Steam game title, price, or platforms.
When the user asks for a poster, photo, image, or official art of an anime, use anime_search (not web_search).
When the user asks for a Steam header, capsule, or cover of a game, use steam_search.
Ukrainian examples:
"розкажи про Альбедо" → entity_lookup, query Albedo (ambiguous)
"хто така Райден у геншині?" → game_search, query Raiden
"хто такий Гілліман у Warhammer 40k?" → game_search, query Guilliman
"хто така Кафка у стар рейлі?" → game_search, query Kafka
"розкажи про Hades у стімі" → steam_search, query Hades
"скільки коштує Elden Ring в Steam?" → steam_search, query Elden Ring
"що за гра Відьмак 3?" → steam_search, query The Witcher 3
"новини Steam" → steam_news
"що нового в іграх" → steam_news
"що нового?" → none (ordinary chat, not Steam news)
"Юко, коротко: що нового?" → none (ordinary chat; коротко is not a game name)
"новини Відьмак 3" → steam_news, query The Witcher 3
"яка ціна Netflix" → stock, query NFLX
"скільки коштує акція Sony" → stock, query 6758.T
"який зараз індекс" → stock, query index
"дайджест акцій" → stock, query digest
"stock digest" → stock, query digest
"MVS-Index" → stock, query index
"розкажи про Атаку Титанів" → anime_search, query Attack on Titan
"розкажи про Фрірен" → anime_search, query Фрірен
"що озвучив Melodic Voice" → anime_team
"скільки серій Melvoice озвучив у Фрірен" → anime_team, query Фрірен
"останні релізи Melvoice" → anime_team
"що там нового в аніме" → anime_airing
"А в українській озвучці ?" after an anime what's-new ask → anime_airing for the latest Ukrainian dub releases
"Melodic Voice" after that Ukrainian-dub follow-up → anime_team for Melvoice latest releases
"дай посилання" after a Mikai title or team answer → anime_search or anime_team for that same title
"скинь постер Frieren" → anime_search, query Frieren
"покажи фото High School DxD" → anime_search, query High School DxD
"find images of Sousou no Frieren" → anime_search, query Sousou no Frieren
"що таке DDR5?" → entity_lookup, query DDR5
"погугли пружини під пірамідами" → web_search, query pyramid springs
"Юко знайди Фрірен Аніме" → anime_search, query Frieren
"find Frieren anime" → anime_search, query Frieren
"знайди хороше аніме" → web_search, query good anime
"знайди аніме українською" → web_search, query anime in Ukrainian
"знайди інформацію про каву" → web_search, query coffee
"Погугли" after a recent topic → web_search, query is that recent topic
"останні відкриття про піраміди" → web_search, query latest pyramid discoveries
"зроби опитування" → poll_create
"давай голосування, що дивимось" → poll_create
"зроби опитування хто з них краще" → poll_create
"зроби меню з кнопочками і текстом і фото" → poll_create
"зроби меню карток таро" → none (catalog menu, not a poll)
"розклади карти таро" → none (tarot spread, not a poll)
"tarot spread" → none (tarot spread, not a poll)
"меню персонажів геншин" → none (catalog menu, not a poll)
"Аналіз юко" → none (ordinary chat about Yuko)
"Аналіз Юко" → none (ordinary chat about Yuko; the tarot analysis button is a callback)
"""


@dataclass(frozen=True, slots=True)
class IntentResult:
    intent: str
    query: str | None = None
    ambiguous: bool = False


class IntentClassifier(Protocol):
    async def classify(self, *, text: str, context: str, deps: AgentDeps) -> IntentResult: ...


class PydanticIntentAgent:
    def __init__(self, models: ModelClient) -> None:
        self._models = models
        self._agent = Agent(output_type=IntentOutput, deps_type=AgentDeps, instructions=_PROMPT)

    async def classify(self, *, text: str, context: str, deps: AgentDeps) -> IntentResult:
        prompt = f"{context}\n\nLatest message: {text}".strip()
        result = await self._models.run(
            self._agent,
            prompt,
            role=ModelRole.CLASSIFY,
            deps=deps,
        )
        output = result.output
        query = (output.query or "").strip() or None
        return IntentResult(intent=output.intent, query=query, ambiguous=output.ambiguous)
