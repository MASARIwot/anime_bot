from services import db


async def set_opted_out(user_id: int, opted_out: bool, username: str | None = None) -> None:
    async with db.get_db() as conn:
        await conn.execute(
            """
            INSERT INTO users (user_id, username, opted_out) VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                opted_out = excluded.opted_out,
                username = COALESCE(excluded.username, users.username)
            """,
            (user_id, username, int(opted_out)),
        )
        await conn.commit()


async def is_opted_out(user_id: int) -> bool:
    async with db.get_db() as conn:
        async with conn.execute(
            "SELECT opted_out FROM users WHERE user_id = ?", (user_id,)
        ) as cur:
            row = await cur.fetchone()
    return bool(row and row[0])
