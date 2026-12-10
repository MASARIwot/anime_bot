import json
import logging

from openai import AsyncOpenAI

from agent.state import AgentState
from config import OPENAI_API_KEY

logger = logging.getLogger(__name__)

_client = AsyncOpenAI(api_key=OPENAI_API_KEY)

_VIBE_PROMPT = """\
You are a mood classifier for a Ukrainian anime café group chat.
Given the recent conversation and the latest message, pick the single word
that best describes the current conversational vibe.

Return JSON only — no extra text:
{"vibe": "excited" | "chill" | "sad" | "chaotic" | "serious" | "playful"}
"""

_DEFAULT_VIBE = "chill"


async def classify_vibe(state: AgentState) -> AgentState:
    chat_context = state.get("chat_context", "")
    text = state["text"]
    user_content = f"{chat_context}\n\nLatest message: {text}".strip()

    try:
        response = await _client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": _VIBE_PROMPT},
                {"role": "user", "content": user_content},
            ],
            response_format={"type": "json_object"},
            max_tokens=50,
        )
        raw = (response.choices[0].message.content or "").strip()
        data = json.loads(raw)
        vibe = data.get("vibe") or _DEFAULT_VIBE
    except Exception as e:
        logger.warning("[vibe] error: %s", e)
        vibe = _DEFAULT_VIBE

    return {**state, "vibe": vibe}
