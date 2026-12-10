import pytest

from services import db, vector_memory
from services.memory import append_history


@pytest.mark.asyncio
async def test_semantic_search_ranks_by_similarity(monkeypatch):
    await db.init_db()

    embeddings = {
        "close match": [0.9, 0.1],
        "far match": [0.0, 1.0],
    }

    async def fake_embed(text):
        if text == "query":
            return [1.0, 0.0]
        return embeddings.get(text)

    monkeypatch.setattr(vector_memory, "embed", fake_embed)

    await append_history(1, None, "user", "close match", embedding=[0.9, 0.1])
    await append_history(1, None, "user", "far match", embedding=[0.0, 1.0])

    results = await vector_memory.search(1, "query", k=1)
    assert results == ["close match"]


@pytest.mark.asyncio
async def test_semantic_search_returns_empty_when_embedding_fails(monkeypatch):
    await db.init_db()

    async def fake_embed(text):
        return None

    monkeypatch.setattr(vector_memory, "embed", fake_embed)

    results = await vector_memory.search(1, "query", k=5)
    assert results == []


def test_cosine_similarity_identical_vectors_is_one():
    assert vector_memory._cosine_similarity([1.0, 2.0], [1.0, 2.0]) == pytest.approx(1.0)


def test_cosine_similarity_orthogonal_vectors_is_zero():
    assert vector_memory._cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
