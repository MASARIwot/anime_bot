import pytest

from services import db


@pytest.mark.asyncio
async def test_init_db_seeds_menu_and_blocklist():
    await db.init_db()
    async with db.get_db() as conn:
        async with conn.execute("SELECT COUNT(*) FROM menu_items") as cur:
            menu_count = (await cur.fetchone())[0]
        async with conn.execute("SELECT COUNT(*) FROM blocklist_keywords") as cur:
            blocklist_count = (await cur.fetchone())[0]

    assert menu_count > 0
    assert blocklist_count > 0


@pytest.mark.asyncio
async def test_init_db_is_idempotent():
    await db.init_db()
    async with db.get_db() as conn:
        async with conn.execute("SELECT COUNT(*) FROM menu_items") as cur:
            count_after_first_init = (await cur.fetchone())[0]

    await db.init_db()  # should not duplicate seed rows
    async with db.get_db() as conn:
        async with conn.execute("SELECT COUNT(*) FROM menu_items") as cur:
            count_after_second_init = (await cur.fetchone())[0]

    assert count_after_second_init == count_after_first_init


def test_pack_unpack_embedding_roundtrip():
    vector = [0.1, 0.2, 0.3]
    assert db.unpack_embedding(db.pack_embedding(vector)) == vector
