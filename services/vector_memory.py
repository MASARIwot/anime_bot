"""Long-term semantic memory: embed messages on write, recall via cosine
similarity on read. No external vector DB — embeddings live as BLOBs in
SQLite and similarity is computed in Python (fine at this chat's scale)."""

import logging
import math

from openai import AsyncOpenAI

from config import OPENAI_API_KEY
from services import db

logger = logging.getLogger(__name__)

_client = AsyncOpenAI(api_key=OPENAI_API_KEY)
EMBEDDING_MODEL = "text-embedding-3-small"


async def embed(text: str) -> list[float] | None:
    """Embed a piece of text. Returns None on failure so callers can degrade
    gracefully (skip storing/searching rather than raising)."""
    if not text or not text.strip():
        return None
    try:
        response = await _client.embeddings.create(model=EMBEDDING_MODEL, input=text)
        return response.data[0].embedding
    except Exception as e:
        logger.warning("[vector_memory] embed error: %s", e)
        return None


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


async def search(user_id: int, query_text: str, k: int = 5) -> list[str]:
    """Return up to k most semantically relevant past messages for this user."""
    query_embedding = await embed(query_text)
    if query_embedding is None:
        return []

    async with db.get_db() as conn:
        async with conn.execute(
            "SELECT content, embedding FROM messages WHERE user_id = ? AND embedding IS NOT NULL",
            (user_id,),
        ) as cur:
            rows = await cur.fetchall()

    scored: list[tuple[float, str]] = []
    for content, embedding_blob in rows:
        embedding = db.unpack_embedding(embedding_blob)
        scored.append((_cosine_similarity(query_embedding, embedding), content))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [content for _, content in scored[:k]]
