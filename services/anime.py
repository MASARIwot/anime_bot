import json
import aiohttp
from datetime import datetime
from openai import AsyncOpenAI
from config import OPENAI_API_KEY
from services.web_search import build_web_context

JIKAN_BASE = "https://api.jikan.moe/v4"
_client = AsyncOpenAI(api_key=OPENAI_API_KEY)

_WEB_FALLBACK_KEYWORDS = [
    "google", "search", "find", "look up",
    "пошукай", "погугли", "гугл", "знайди",
    "новини", "news", "latest", "сьогодні", "цього тижня",
]

_CLASSIFIER_PROMPT = """\
You are a classifier. The user message may be in Ukrainian or English.
Decide the primary intent of the message.

Return JSON only — no extra text:
{"intent": "airing", "query": null}              — asking what's currently airing / new this season
{"intent": "search", "query": "<title>"}         — asking about a specific anime (extract English or romaji title)
{"intent": "web_search", "query": "<query>"}     — asking to search/google something, find news, or get current info NOT about a specific anime title
{"intent": "none", "query": null}                — casual chat, coffee, opinions — no lookup needed

Examples:
"що зараз виходить?" → {"intent": "airing", "query": null}
"що нового з Demon Slayer?" → {"intent": "search", "query": "Demon Slayer"}
"розкажи про Атаку Титанів" → {"intent": "search", "query": "Attack on Titan"}
"яка кава смачніша?" → {"intent": "none", "query": null}
"погугли новини аніме цього тижня" → {"intent": "web_search", "query": "anime news this week"}
"що нового в світі" → {"intent": "web_search", "query": "latest world news"}
"знайди інформацію про v60 каву" → {"intent": "web_search", "query": "v60 coffee brewing"}
"""


async def _classify(text: str) -> tuple[str, str | None]:
    """Returns (intent, query). Intent: 'airing' | 'search' | 'none'."""
    try:
        resp = await _client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": _CLASSIFIER_PROMPT},
                {"role": "user", "content": text},
            ],
            response_format={"type": "json_object"},
            max_tokens=600,
        )
        raw = (resp.choices[0].message.content or "").strip()
        data = json.loads(raw)
        return data.get("intent", "none"), data.get("query")
    except Exception as e:
        print(f"[anime classifier] error: {e}")
        return "none", None


def _should_fallback_to_web_search(text: str) -> bool:
    lower = text.lower()
    return any(kw in lower for kw in _WEB_FALLBACK_KEYWORDS)


async def enrich_context(text: str) -> str | None:
    """Classify the message and inject live Jikan data if relevant."""
    intent, query = await _classify(text)
    today = datetime.now().strftime("%B %Y")

    try:
        if intent == "airing":
            shows = await get_currently_airing(limit=8)
            if not shows:
                return None
            lines = [f"[Live currently-airing anime from Jikan API, {today}:]"]
            for s in shows:
                lines.append(f"• {s['title']} — ⭐ {s['score']} | {s['synopsis']}")
            return "\n".join(lines)

        if intent == "search" and query:
            anime = await search_anime(query)
            if not anime:
                return None
            return (
                f"[Live anime data from Jikan API, {today}:]\n"
                f"Title: {anime['title']}\n"
                f"Score: {anime['score']} | Status: {anime['status']}\n"
                f"Synopsis: {anime['synopsis']}\n"
                f"URL: {anime['url']}"
            )

        if intent == "web_search" and query:
            return await build_web_context(query)

        # Safety net: if classifier missed but user clearly asks to search, do web lookup anyway.
        if intent == "none" and _should_fallback_to_web_search(text):
            return await build_web_context(text)

    except Exception as e:
        print(f"[anime enrich] error: {e}")

    return None


async def get_currently_airing(limit: int = 5) -> list[dict]:
    async with aiohttp.ClientSession() as session:
        async with session.get(f"{JIKAN_BASE}/seasons/now?limit={limit}") as r:
            data = await r.json()
            return [
                {
                    "title": a["title"],
                    "score": a.get("score", "N/A"),
                    "synopsis": (a.get("synopsis") or "")[:120] + "...",
                }
                for a in data.get("data", [])[:limit]
            ]


async def search_anime(query: str) -> dict | None:
    async with aiohttp.ClientSession() as session:
        async with session.get(f"{JIKAN_BASE}/anime?q={query}&limit=1") as r:
            data = await r.json()
            results = data.get("data", [])
            if not results:
                return None
            a = results[0]
            images = a.get("images", {})
            image_url = (
                images.get("jpg", {}).get("large_image_url")
                or images.get("jpg", {}).get("image_url")
            )
            return {
                "title": a["title"],
                "score": a.get("score", "N/A"),
                "status": a.get("status", ""),
                "synopsis": (a.get("synopsis") or "")[:200] + "...",
                "url": a.get("url", ""),
                "image_url": image_url,
            }


def format_airing(shows: list[dict]) -> str:
    lines = ["*Currently Airing* 📺\n"]
    for s in shows:
        lines.append(f"*{s['title']}* — ⭐ {s['score']}\n_{s['synopsis']}_\n")
    return "\n".join(lines)
