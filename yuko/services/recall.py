"""Load topic-scoped context for one turn.

The reply cue is assembled here, once, from the stored bot snippet or the
quoted reply text. The gate only decides whether Yuko answers.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from yuko.domain.memory import Fact, Message, Summary
from yuko.domain.replied import RepliedBotMessage
from yuko.domain.turn import TurnRequest
from yuko.repositories.facts import FactRepository
from yuko.repositories.messages import MessageRepository
from yuko.repositories.summaries import SummaryRepository
from yuko.repositories.users import UserRepository

THREAD_LIMIT = 30
USER_LIMIT = 20
EMBEDDED_LIMIT = 400
MEMORY_LIMIT = 5


@dataclass(slots=True)
class RecalledContext:
    thread_lines: list[Message] = field(default_factory=list)
    user_turns: list[Message] = field(default_factory=list)
    facts: list[Fact] = field(default_factory=list)
    summaries: list[Summary] = field(default_factory=list)
    memories: list[str] = field(default_factory=list)
    reply_context: str = ""
    prompt_block: str = ""


def cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    norm_left = math.sqrt(sum(a * a for a in left))
    norm_right = math.sqrt(sum(b * b for b in right))
    if norm_left == 0 or norm_right == 0:
        return 0.0
    return dot / (norm_left * norm_right)


class RecallService:
    def __init__(
        self,
        messages: MessageRepository,
        facts: FactRepository,
        summaries: SummaryRepository,
        users: UserRepository,
    ) -> None:
        self._messages = messages
        self._facts = facts
        self._summaries = summaries
        self._users = users

    async def load(
        self,
        request: TurnRequest,
        *,
        query_embedding: list[float] | None = None,
        replied: RepliedBotMessage | None = None,
    ) -> RecalledContext:
        thread_rows = await self._messages.recent_in_thread(request.chat_id, request.thread_id, THREAD_LIMIT)
        visible: list[Message] = []
        opted: dict[int, bool] = {}
        for row in thread_rows:
            if row.user_id not in opted:
                author = await self._users.get(row.user_id)
                opted[row.user_id] = bool(author and author.opted_out)
            if opted[row.user_id] and row.role == "user":
                continue
            visible.append(row)
        visible.reverse()

        if request.chat_type == "private":
            user_rows = await self._messages.recent_for_user(request.chat_id, request.user_id, USER_LIMIT)
        else:
            user_rows = await self._messages.recent_for_user(request.chat_id, request.user_id, USER_LIMIT)
        user_rows = list(reversed(user_rows))

        facts = await self._facts.list_for_chat(request.user_id, request.chat_id, confirmed_only=True)
        facts = [fact for fact in facts if fact.origin_chat_id == request.chat_id and fact.confirmed]

        chat_summaries = await self._summaries.list_for_chat(request.chat_id, request.thread_id, limit=20)
        user_summaries = await self._summaries.list_for_user(request.chat_id, request.user_id, limit=20)
        summaries = [
            item
            for item in chat_summaries
            if item.kind in {"chat", "chat_open"} or (
                item.kind == "user" and item.user_id == request.user_id
            )
        ]
        for item in user_summaries:
            if item.user_id == request.user_id and item not in summaries:
                summaries.append(item)
        if query_embedding and any(item.embedding for item in summaries):
            summaries = sorted(
                summaries,
                key=lambda item: (
                    cosine(query_embedding, item.embedding) if item.embedding else -1.0,
                    item.id,
                ),
                reverse=True,
            )[:5]
        else:
            summaries = summaries[:5]

        memories: list[str] = []
        if query_embedding:
            embedded = await self._messages.recent_embedded(request.chat_id, request.user_id, EMBEDDED_LIMIT)
            scored = [
                (cosine(query_embedding, row.embedding or []), row.content)
                for row in embedded
                if row.embedding
            ]
            scored.sort(key=lambda pair: pair[0], reverse=True)
            memories = [content for score, content in scored[:MEMORY_LIMIT] if score > 0]

        reply_parts: list[str] = []
        if replied is not None:
            reply_parts.append(replied.cue())
        elif request.reply_text:
            reply_parts.append(f"[User replied to message: '{request.reply_text[:500]}']")
        reply_context = "\n".join(reply_parts)

        lines = [f"{row.role}:{row.user_id}: {row.content}" for row in visible]
        history = [f"{row.role}: {row.content}" for row in user_rows]
        fact_lines = [f"{fact.key}: {fact.value}" for fact in facts]
        summary_lines = [item.summary for item in summaries]
        blocks = []
        if lines:
            blocks.append("[Recent lines in this chat and topic:]\n" + "\n".join(lines))
        if history:
            blocks.append("[This user's recent turns in this chat:]\n" + "\n".join(history))
        if fact_lines:
            blocks.append("[Facts remembered in this chat:]\n" + "\n".join(fact_lines))
        if summary_lines:
            blocks.append("[Relevant summaries:]\n" + "\n".join(summary_lines))
        if memories:
            blocks.append("[Semantically related earlier lines:]\n" + "\n".join(memories))
        if reply_context:
            blocks.append(reply_context)

        return RecalledContext(
            thread_lines=visible,
            user_turns=user_rows,
            facts=facts,
            summaries=summaries,
            memories=memories,
            reply_context=reply_context,
            prompt_block="\n\n".join(blocks),
        )
