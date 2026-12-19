"""Delete stored rows after the accepted retention periods."""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass

from yuko.repositories.gaps import GapRepository
from yuko.repositories.messages import MessageRepository
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.repositories.retention import PostgresRetentionRepository
from yuko.repositories.summaries import SummaryRepository
from yuko.services.summaries import SummaryService

logger = logging.getLogger(__name__)

RAW_MESSAGE_DAYS = 30
SUMMARY_DAYS = 180
REPORT_DAYS = 180
WARN_DAYS = 180
FEEDBACK_DAYS = 180
GAP_SIGNAL_DAYS = 180
WATCH_RUN_DAYS = 90
BOT_SNIPPET_DAYS = 30
OPS_EVENT_DAYS = 30
PENDING_GRACE_DAYS = 1


@dataclass(frozen=True, slots=True)
class RetentionResult:
    messages: int = 0
    summaries: int = 0
    reports: int = 0
    warns: int = 0
    feedback: int = 0
    watch_runs: int = 0
    bot_messages: int = 0
    ops_events: int = 0
    pending_actions: int = 0
    gap_signals: int = 0


class RetentionService:
    """Raw messages expire at 30 days. Facts stay until a person deletes them."""

    def __init__(
        self,
        messages: MessageRepository,
        summaries: SummaryRepository,
        pending: PendingActionRepository,
        retention: PostgresRetentionRepository,
        summary_service: SummaryService,
        gaps: GapRepository | None = None,
    ) -> None:
        self._messages = messages
        self._summaries = summaries
        self._pending = pending
        self._retention = retention
        self._summary_service = summary_service
        self._gaps = gaps

    async def run(self) -> RetentionResult:
        expired = await self._messages.older_than(days=RAW_MESSAGE_DAYS)
        grouped: dict[tuple[int, int], list] = defaultdict(list)
        for row in expired:
            grouped[(row.chat_id, row.thread_id)].append(row)
        for batch in grouped.values():
            try:
                await self._summary_service.summarize_expiring(batch)
            except Exception as exc:
                logger.warning("Expiring summary failed: %s", type(exc).__name__)
        deleted = await self._messages.delete_ids([row.id for row in expired])
        return RetentionResult(
            messages=deleted,
            summaries=await self._summaries.delete_older_than(days=SUMMARY_DAYS),
            reports=await self._retention.delete_reports_older_than(days=REPORT_DAYS),
            warns=await self._retention.delete_warns_older_than(days=WARN_DAYS),
            feedback=await self._retention.delete_feedback_older_than(days=FEEDBACK_DAYS),
            watch_runs=await self._retention.delete_watch_runs_older_than(days=WATCH_RUN_DAYS),
            bot_messages=await self._messages.delete_bot_messages_older_than(days=BOT_SNIPPET_DAYS),
            ops_events=await self._retention.delete_ops_events_older_than(days=OPS_EVENT_DAYS),
            pending_actions=await self._pending.delete_expired(grace_days=PENDING_GRACE_DAYS),
            gap_signals=(
                await self._gaps.delete_older_than(days=GAP_SIGNAL_DAYS) if self._gaps is not None else 0
            ),
        )
