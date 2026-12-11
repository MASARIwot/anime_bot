"""Apply remember candidates after a reply."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from yuko.agents.deps import AgentDeps
from yuko.agents.sensitivity import SensitivityChecker
from yuko.domain.turn import RememberCandidate
from yuko.repositories.facts import FactRepository
from yuko.repositories.pending_actions import PendingActionRepository


class MemoryService:
    def __init__(
        self,
        facts: FactRepository,
        pending: PendingActionRepository,
        sensitivity: SensitivityChecker | None = None,
    ) -> None:
        self._facts = facts
        self._pending = pending
        self._sensitivity = sensitivity

    async def apply(
        self,
        *,
        user_id: int,
        chat_id: int,
        thread_id: int,
        candidates: tuple[RememberCandidate, ...],
        deps: AgentDeps,
    ) -> list[str]:
        """Save ordinary facts quietly. Sensitive, uncertain, and corrections wait for confirmation."""
        actions: list[str] = []
        for candidate in candidates:
            key = candidate.key.strip().lower()
            value = candidate.value.strip()
            if not key or not value:
                continue
            existing = await self._facts.get(user_id, chat_id, key)
            sensitivity = candidate.sensitivity
            if sensitivity not in {"ordinary", "sensitive", "uncertain"}:
                if self._sensitivity is not None:
                    try:
                        sensitivity = await self._sensitivity.classify(key=key, value=value, deps=deps)
                    except Exception:
                        sensitivity = "uncertain"
                else:
                    sensitivity = "uncertain"
            correction = existing is not None and existing.confirmed and existing.value != value
            if sensitivity == "ordinary" and not correction:
                if existing is not None and not existing.confirmed:
                    # An unconfirmed candidate does not replace a confirmed value.
                    # A quiet ordinary write may replace an earlier unconfirmed row.
                    pass
                await self._facts.upsert(
                    user_id=user_id,
                    origin_chat_id=chat_id,
                    key=key,
                    value=value,
                    sensitivity="ordinary",
                    confirmed=True,
                    scope="chat",
                )
                actions.append("saved")
                continue

            if existing is not None and existing.confirmed:
                await self._pending.add(
                    kind="confirm_fact",
                    chat_id=chat_id,
                    owner_user_id=user_id,
                    thread_id=thread_id,
                    expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                    payload={
                        "key": key,
                        "value": value,
                        "sensitivity": "uncertain" if correction else sensitivity,
                        "origin_chat_id": chat_id,
                    },
                )
                actions.append("confirm")
                continue

            await self._facts.upsert(
                user_id=user_id,
                origin_chat_id=chat_id,
                key=key,
                value=value,
                sensitivity=sensitivity if sensitivity in {"sensitive", "uncertain"} else "uncertain",
                confirmed=False,
                scope="chat",
            )
            await self._pending.add(
                kind="confirm_fact",
                chat_id=chat_id,
                owner_user_id=user_id,
                thread_id=thread_id,
                expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                payload={
                    "key": key,
                    "value": value,
                    "sensitivity": sensitivity,
                    "origin_chat_id": chat_id,
                },
            )
            actions.append("confirm")
        return actions
