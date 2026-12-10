from services import db

HISTORY_MAX = 20  # messages (10 exchanges) kept per user for short-term context
CHAT_LOG_MAX = 30  # recent group messages fed as context


async def load_facts(user_id: int) -> dict:
    async with db.get_db() as conn:
        async with conn.execute(
            "SELECT key, value FROM facts WHERE user_id = ?", (user_id,)
        ) as cur:
            rows = await cur.fetchall()
    return {key: value for key, value in rows}


async def update_facts(user_id: int, new_facts: dict) -> None:
    """Merge new facts into existing ones."""
    async with db.get_db() as conn:
        for key, value in new_facts.items():
            await conn.execute(
                """
                INSERT INTO facts (user_id, key, value, updated_at)
                VALUES (?, ?, ?, datetime('now'))
                ON CONFLICT(user_id, key)
                DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (user_id, key, str(value)),
            )
        await conn.commit()


async def append_history(
    user_id: int,
    chat_id: int | None,
    role: str,
    content: str,
    embedding: list[float] | None = None,
) -> int:
    """Insert a message row (doubles as short-term history and the semantic
    memory corpus). Returns the new row id."""
    async with db.get_db() as conn:
        cur = await conn.execute(
            "INSERT INTO messages (user_id, chat_id, role, content, embedding) VALUES (?, ?, ?, ?, ?)",
            (
                user_id,
                chat_id,
                role,
                content,
                db.pack_embedding(embedding) if embedding is not None else None,
            ),
        )
        await conn.commit()
        return cur.lastrowid


async def load_history(user_id: int, limit: int = HISTORY_MAX) -> list[dict]:
    async with db.get_db() as conn:
        async with conn.execute(
            "SELECT role, content FROM messages WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        ) as cur:
            rows = await cur.fetchall()
    return [{"role": role, "content": content} for role, content in reversed(rows)]


# --- Group chat log (all messages, regardless of whether Yuko replied) ---


async def append_chat_log(
    chat_id: int, user_id: int | None, username: str, text: str
) -> None:
    async with db.get_db() as conn:
        await conn.execute(
            "INSERT INTO group_messages (chat_id, user_id, username, text) VALUES (?, ?, ?, ?)",
            (chat_id, user_id, username, text),
        )
        # keep only the most recent CHAT_LOG_MAX rows per chat
        await conn.execute(
            """
            DELETE FROM group_messages
            WHERE chat_id = ? AND id NOT IN (
                SELECT id FROM group_messages WHERE chat_id = ? ORDER BY id DESC LIMIT ?
            )
            """,
            (chat_id, chat_id, CHAT_LOG_MAX),
        )
        await conn.commit()


async def load_chat_log(chat_id: int, limit: int = CHAT_LOG_MAX) -> list[dict]:
    async with db.get_db() as conn:
        async with conn.execute(
            "SELECT username, text FROM group_messages WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
            (chat_id, limit),
        ) as cur:
            rows = await cur.fetchall()
    return [{"username": username, "text": text} for username, text in reversed(rows)]


async def format_chat_log(chat_id: int) -> str:
    log = await load_chat_log(chat_id)
    if not log:
        return ""
    lines = [f"{e['username']}: {e['text']}" for e in log]
    return "[Recent group conversation:]\n" + "\n".join(lines)
