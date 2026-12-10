import pytest

from services import db
from services.memory import (
    append_chat_log,
    append_history,
    load_chat_log,
    load_facts,
    load_history,
    update_facts,
)


@pytest.mark.asyncio
async def test_facts_roundtrip_and_merge():
    await db.init_db()

    await update_facts(1, {"favorite_anime": "Cowboy Bebop"})
    facts = await load_facts(1)
    assert facts["favorite_anime"] == "Cowboy Bebop"

    await update_facts(1, {"favorite_drink": "V60"})
    facts = await load_facts(1)
    assert facts == {"favorite_anime": "Cowboy Bebop", "favorite_drink": "V60"}

    await update_facts(1, {"favorite_anime": "One Piece"})
    facts = await load_facts(1)
    assert facts["favorite_anime"] == "One Piece"


@pytest.mark.asyncio
async def test_history_roundtrip_preserves_order():
    await db.init_db()

    await append_history(1, 100, "user", "hello")
    await append_history(1, 100, "assistant", "hi there")

    history = await load_history(1)
    assert history == [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "hi there"},
    ]


@pytest.mark.asyncio
async def test_chat_log_trims_to_max(monkeypatch):
    await db.init_db()
    import services.memory as memory_module

    monkeypatch.setattr(memory_module, "CHAT_LOG_MAX", 3)

    for i in range(5):
        await append_chat_log(42, 1, "alice", f"msg {i}")

    log = await load_chat_log(42)
    assert [entry["text"] for entry in log] == ["msg 2", "msg 3", "msg 4"]
