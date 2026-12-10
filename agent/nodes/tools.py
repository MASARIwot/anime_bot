import logging
from datetime import datetime

from agent.state import AgentState
from services.anime import get_currently_airing, search_anime
from services.web_search import build_web_context

logger = logging.getLogger(__name__)


async def run_tools(state: AgentState) -> AgentState:
    """Fetch live context for text-based intents. vision/video intents are
    handled directly by the respond node (multimodal content), not here."""
    intent = state.get("intent", "none")
    query = state.get("intent_query")
    today = datetime.now().strftime("%B %Y")
    tool_context = None
    anime_context = None
    airing_shows = None

    try:
        if intent == "anime_airing":
            shows = await get_currently_airing(limit=8)
            if shows:
                lines = [f"[Live currently-airing anime from Jikan API, {today}:]"]
                for s in shows:
                    lines.append(f"• {s['title']} — ⭐ {s['score']} | {s['synopsis']}")
                lines.append(
                    "[Note: these titles will also appear as tappable buttons below "
                    "your reply — do NOT list them again in your text. Just give a "
                    "short one-sentence intro and let the user pick a button.]"
                )
                tool_context = anime_context = "\n".join(lines)
                airing_shows = shows

        elif intent == "anime_search" and query:
            anime = await search_anime(query)
            if anime:
                tool_context = anime_context = (
                    f"[Live anime data from Jikan API, {today}:]\n"
                    f"Title: {anime['title']}\n"
                    f"Score: {anime['score']} | Status: {anime['status']}\n"
                    f"Synopsis: {anime['synopsis']}\n"
                    f"URL: {anime['url']}"
                )

        elif intent == "web_search" and query:
            tool_context = await build_web_context(query)

    except Exception as e:
        logger.warning("[tools] error: %s", e)

    return {
        **state,
        "tool_context": tool_context,
        "anime_context": anime_context,
        "airing_shows": airing_shows,
    }
