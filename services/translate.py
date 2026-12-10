import logging

from openai import AsyncOpenAI

from config import OPENAI_API_KEY

logger = logging.getLogger(__name__)

_client = AsyncOpenAI(api_key=OPENAI_API_KEY)

_SYSTEM_PROMPT = (
    "Translate the user's text to Ukrainian. Keep anime/show titles and proper "
    "nouns unchanged. Return ONLY the translation — no notes, no quotes."
)


async def translate_to_uk(text: str) -> str:
    """Translate English text to Ukrainian. Returns the original text on failure
    so callers degrade gracefully instead of breaking."""
    if not text or not text.strip():
        return text
    try:
        response = await _client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": text},
            ],
            max_tokens=400,
        )
        translated = (response.choices[0].message.content or "").strip()
        return translated or text
    except Exception as e:
        logger.warning("[translate] error: %s", e)
        return text
