"""Keep a fact that still needs Save / Skip out of the group reply.

A group turn that queues a confirmation always uses the hold line.
Ordinary quiet saves may still be acknowledged. Direct chats keep the
model reply. Domain only — no I/O.
"""

from __future__ import annotations

_GROUP_CHATS = frozenset({"group", "supergroup"})


class PendingMemoryReplyPolicy:
    """Replace a group reply when a fact still needs private Save / Skip."""

    def holds(self, *, pending: bool, chat_type: str) -> bool:
        return pending and chat_type in _GROUP_CHATS

    def fit(
        self,
        reply: str,
        *,
        pending: bool,
        chat_type: str,
        hold: str,
    ) -> str:
        if not self.holds(pending=pending, chat_type=chat_type):
            return reply
        return hold
