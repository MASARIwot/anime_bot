import base64
import json
import logging

from openai import AsyncOpenAI

from agent.state import AgentState
from agent.text_utils import is_name_only_ping
from config import OPENAI_API_KEY
from persona import build_system_prompt
from services.memory import load_history

logger = logging.getLogger(__name__)

_client = AsyncOpenAI(api_key=OPENAI_API_KEY)
MODEL = "gpt-4o-mini"

_EMPTY_RESPONSE = {"text": "", "sticker": None, "remember": None, "anime_image": None}


def _build_user_text(state: AgentState) -> str:
    direct_ping_context = ""
    if state.get("reply_trigger") == "direct" and is_name_only_ping(state["text"]):
        direct_ping_context = (
            "[Direct ping only: user is addressing you by name. Respond with a "
            "short friendly check-in and do not mention any anime title unless "
            "explicitly asked.]"
        )

    reply_trigger = state.get("reply_trigger")
    parts = [
        state.get("chat_context"),
        state.get("tool_context"),
        reply_trigger if reply_trigger != "direct" else None,
        state.get("reply_context"),
        direct_ping_context,
    ]
    context = "\n\n".join(filter(None, parts))
    text = state["text"]
    return f"{context}\n{text}".strip() if context else text


def _build_user_content(state: AgentState, user_text: str):
    vision_target = state.get("vision_target")
    video_frames = state.get("video_frames")

    if vision_target:
        image_bytes, mime_type = vision_target
        encoded = base64.b64encode(image_bytes).decode("ascii")
        return [
            {
                "type": "text",
                "text": f"{user_text}\n\n[User explicitly asked about an image. Analyze the image directly.]",
            },
            {
                "type": "image_url",
                "image_url": {"url": f"data:{mime_type};base64,{encoded}"},
            },
        ]

    if video_frames:
        content = [
            {
                "type": "text",
                "text": f"{user_text}\n\n[User explicitly asked about a video. These are "
                "evenly spaced frames from the clip — analyze it directly.]",
            }
        ]
        for frame_bytes in video_frames:
            encoded = base64.b64encode(frame_bytes).decode("ascii")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
                }
            )
        return content

    return user_text


def _parse_response(raw: str) -> dict:
    if not raw:
        return dict(_EMPTY_RESPONSE)
    result = json.loads(raw)
    return {
        "text": result.get("text", ""),
        "sticker": result.get("sticker"),
        "remember": result.get("remember"),
        "anime_image": result.get("anime_image"),
    }


async def respond(state: AgentState) -> AgentState:
    user_id = state["user_id"]
    system_prompt = await build_system_prompt(
        state.get("facts"), state.get("vibe"), state.get("memories")
    )
    history = await load_history(user_id)
    user_text = _build_user_text(state)
    user_content = _build_user_content(state, user_text)

    messages = [
        {"role": "system", "content": system_prompt},
        *history,
        {"role": "user", "content": user_content},
    ]

    try:
        completion = await _client.chat.completions.create(
            model=MODEL,
            messages=messages,
            response_format={"type": "json_object"},
        )
        raw = (completion.choices[0].message.content or "").strip()
        if not raw:
            logger.warning(
                "[respond] empty content: finish_reason=%s",
                completion.choices[0].finish_reason,
            )
            parsed = dict(_EMPTY_RESPONSE)
        else:
            parsed = _parse_response(raw)
    except Exception as e:
        logger.warning("[respond] error: %s", e)
        parsed = dict(_EMPTY_RESPONSE)

    return {**state, "response": parsed}
