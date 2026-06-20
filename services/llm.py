import base64
import json

from openai import AsyncOpenAI

from config import OPENAI_API_KEY
from persona import build_system_prompt
from services.memory import append_history, load_facts, load_history, update_facts

_client = AsyncOpenAI(api_key=OPENAI_API_KEY)


async def ask_yuko(user_message: str, user_id: int, context: str = "") -> dict:
    """Returns {"text": str, "sticker": str | None}"""
    user_facts = load_facts(user_id)
    history = load_history(user_id)

    # build messages array: system + history + optional context + current message
    content = f"{context}\n{user_message}".strip() if context else user_message
    messages = [
        {"role": "system", "content": build_system_prompt(user_facts)},
        *history,
        {"role": "user", "content": content},
    ]

    try:
        response = await _client.chat.completions.create(
            model="gpt-4o-mini",
            messages=messages,
            response_format={"type": "json_object"},
        )
        raw = (response.choices[0].message.content or "").strip()
        if not raw:
            finish = response.choices[0].finish_reason
            print(f"LLM empty content: finish_reason={finish}")
            return {"text": "", "sticker": None, "anime_image": None}
        result = json.loads(raw)

        # persist this exchange
        append_history(user_id, "user", user_message)
        if result.get("text"):
            append_history(user_id, "assistant", result["text"])

        # persist any new entity facts
        if result.get("remember"):
            update_facts(user_id, result["remember"])

        return {
            "text": result.get("text", ""),
            "sticker": result.get("sticker"),
            "anime_image": result.get("anime_image"),
        }

    except Exception as e:
        print(f"LLM error: {e}")
        return {"text": "", "sticker": None}


async def ask_yuko_about_image(
    user_message: str,
    user_id: int,
    image_bytes: bytes,
    mime_type: str,
    context: str = "",
) -> dict:
    """Analyze an image only when the user explicitly asks about it."""
    user_facts = load_facts(user_id)
    history = load_history(user_id)

    content = f"{context}\n{user_message}".strip() if context else user_message
    encoded = base64.b64encode(image_bytes).decode("ascii")
    image_url = f"data:{mime_type};base64,{encoded}"
    messages = [
        {"role": "system", "content": build_system_prompt(user_facts)},
        *history,
        {
            "role": "user",
            "content": [
                {"type": "text", "text": content},
                {"type": "image_url", "image_url": {"url": image_url}},
            ],
        },
    ]

    try:
        response = await _client.chat.completions.create(
            model="gpt-4o-mini",
            messages=messages,
            response_format={"type": "json_object"},
        )
        raw = (response.choices[0].message.content or "").strip()
        if not raw:
            finish = response.choices[0].finish_reason
            print(f"LLM image empty content: finish_reason={finish}")
            return {"text": "", "sticker": None, "anime_image": None}
        result = json.loads(raw)

        append_history(user_id, "user", user_message)
        if result.get("text"):
            append_history(user_id, "assistant", result["text"])

        if result.get("remember"):
            update_facts(user_id, result["remember"])

        return {
            "text": result.get("text", ""),
            "sticker": result.get("sticker"),
            "anime_image": result.get("anime_image"),
        }

    except Exception as e:
        print(f"LLM image error: {e}")
        return {"text": "", "sticker": None, "anime_image": None}
