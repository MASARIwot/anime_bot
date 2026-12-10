import json
import logging

from openai import AsyncOpenAI

from agent.state import AgentState
from agent.telegram_media import extract_target_image, extract_target_video
from agent.text_utils import wants_media_analysis
from config import OPENAI_API_KEY
from services.video import extract_keyframes
from services.web_search import normalize_query

logger = logging.getLogger(__name__)

_client = AsyncOpenAI(api_key=OPENAI_API_KEY)

_WEB_FALLBACK_KEYWORDS = [
    "google",
    "search",
    "find",
    "look up",
    "пошукай",
    "погугли",
    "гугл",
    "знайди",
    "новини",
    "news",
    "latest",
    "сьогодні",
    "цього тижня",
]

_CLASSIFIER_PROMPT = """\
You are a classifier. The user message may be in Ukrainian or English.
You may also be given recent conversation context — use it to resolve
follow-ups and pronouns (e.g. "what season should I start with?" after the
title was mentioned a message or two earlier refers to that title).
Decide the primary intent of the LATEST message.

Return JSON only — no extra text:
{"intent": "airing", "query": null}              — asking what's currently airing / new this season
{"intent": "search", "query": "<title>"}         — asking about a specific anime (extract English or romaji title, resolving from context if needed)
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
Context: "Konosuba" (user just mentioned it)
"but what to watch from it?" → {"intent": "search", "query": "KonoSuba"}
"""


async def _classify(text: str, chat_context: str = "") -> tuple[str, str | None]:
    """Returns (intent, query). Intent: 'airing' | 'search' | 'web_search' | 'none'."""
    user_content = f"{chat_context}\n\nLatest message: {text}" if chat_context else text
    try:
        resp = await _client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": _CLASSIFIER_PROMPT},
                {"role": "user", "content": user_content},
            ],
            response_format={"type": "json_object"},
            max_tokens=600,
        )
        raw = (resp.choices[0].message.content or "").strip()
        data = json.loads(raw)
        return data.get("intent", "none"), data.get("query")
    except Exception as e:
        logger.warning("[route_intent] classifier error: %s", e)
        return "none", None


def _should_fallback_to_web_search(text: str) -> bool:
    lower = text.lower()
    return any(kw in lower for kw in _WEB_FALLBACK_KEYWORDS)


async def route_intent(state: AgentState) -> AgentState:
    message = state["message"]
    text = state["text"]
    bot = state["bot"]

    # Media analysis takes priority over text-based routing when explicitly requested.
    if wants_media_analysis(text, message):
        video = extract_target_video(message)
        if video:
            frames = await extract_keyframes(
                bot, video.file_id, video.file_size, getattr(video, "duration", None)
            )
            if frames:
                return {**state, "intent": "video", "video_frames": frames}

        image_target = await extract_target_image(bot, message)
        if image_target:
            return {**state, "intent": "vision", "vision_target": image_target}

    intent, query = await _classify(text, state.get("chat_context", ""))
    clean_query = (query or "").strip() or None
    if intent == "web_search" and clean_query:
        clean_query = normalize_query(clean_query) or clean_query

    if intent not in {"airing", "search", "web_search"}:
        intent = "none"

    # Safety net: if classifier missed but user clearly asks to search, do web lookup anyway.
    if intent == "none" and _should_fallback_to_web_search(text):
        intent, clean_query = "web_search", (normalize_query(text) or text)

    intent_map = {
        "airing": "anime_airing",
        "search": "anime_search",
        "web_search": "web_search",
        "none": "none",
    }
    return {**state, "intent": intent_map[intent], "intent_query": clean_query}
