"""Opt-out checks. Commands stay available when ordinary messages are ignored."""

from __future__ import annotations

from yuko.domain.user import User
from yuko.repositories.users import UserRepository


class PrivacyService:
    def __init__(self, users: UserRepository) -> None:
        self._users = users

    async def is_opted_out(self, user_id: int) -> bool:
        user = await self._users.get(user_id)
        return bool(user and user.opted_out)

    async def set_opt_out(self, user_id: int, opted_out: bool) -> User | None:
        existing = await self._users.get(user_id)
        if existing is None:
            await self._users.upsert(user_id=user_id)
        return await self._users.set_opt_out(user_id, opted_out)
