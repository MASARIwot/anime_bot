"""Store reports, triage them, and apply authorized staff actions."""

from __future__ import annotations

import html
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from yuko.agents.deps import AgentDeps
from yuko.agents.triage import ReportTriage
from yuko.domain.moderation import Report
from yuko.domain.view import Button, CallbackOutcome, Screen
from yuko.i18n import catalog
from yuko.repositories.chats import ChatRepository
from yuko.repositories.moderation import ModerationRepository
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.repositories.users import UserRepository
from yuko.services.callbacks import parse_callback
from yuko.services.language import choose_language
from yuko.services.memory import callback_data
from yuko.services.moderation import FLOOD_THRESHOLD, FLOOD_WINDOW
from yuko.services.ops import telegram_deep_link
from yuko.services.privacy import PrivacyService
from yuko.settings import ConfigLoader

logger = logging.getLogger(__name__)

DELETE_WINDOW = timedelta(hours=48)
ACTION_TTL = timedelta(days=180)
EXCERPT_LIMIT = 300

MessageDeleter = Callable[[int, int], Awaitable[bool]]
UserBanner = Callable[[int, int], Awaitable[bool]]


def escape(value: str) -> str:
    return html.escape(value or "", quote=False)


@dataclass(slots=True)
class ReportCase:
    ack: str
    report_id: int | None = None
    staff_text: str | None = None
    screen: Screen | None = None
    moderation_chat_id: int | None = None
    reported_user_id: int | None = None
    forward: bool = False
    forward_message_id: int | None = None
    triage_called: bool = False
    buttons: tuple[str, ...] = field(default_factory=tuple)
    undelivered_ack: str = ""

    @property
    def has_staff_post(self) -> bool:
        return self.staff_text is not None and self.moderation_chat_id is not None and self.report_id is not None

    def reply_for(self, *, delivered: bool) -> str:
        """Reporter reply once the staff post settled; never claim a post staff did not get."""
        return self.ack if delivered else self.undelivered_ack


class ReportService:
    def __init__(
        self,
        *,
        moderation: ModerationRepository,
        users: UserRepository,
        chats: ChatRepository,
        pending: PendingActionRepository,
        config: ConfigLoader,
        triage: ReportTriage | None = None,
        privacy: PrivacyService | None = None,
    ) -> None:
        self._moderation = moderation
        self._users = users
        self._chats = chats
        self._pending = pending
        self._config = config
        self._triage = triage
        self._privacy = privacy

    def is_moderator(self, user_id: int) -> bool:
        return user_id in self._config.admin_ids

    async def is_report_action(self, data: str | None) -> bool:
        parsed = parse_callback(data)
        if parsed is None:
            return False
        action = await self._pending.get(parsed[0])
        return action is not None and action.kind == "report_action"

    async def refresh_rights(
        self,
        chat_id: int,
        *,
        bot_is_admin: bool,
        can_delete_messages: bool,
        chat_type: str = "supergroup",
        title: str | None = None,
    ) -> None:
        existing = await self._chats.get(chat_id)
        if existing is None:
            await self._chats.upsert(
                chat_id=chat_id,
                chat_type=chat_type,
                title=title,
                bot_is_admin=bot_is_admin,
                can_delete_messages=can_delete_messages,
            )
            return
        await self._chats.set_membership(
            chat_id,
            status=existing.status or "active",
            bot_is_admin=bot_is_admin,
            can_delete_messages=can_delete_messages,
        )

    async def open_case(
        self,
        *,
        chat_id: int,
        thread_id: int,
        reporter_id: int,
        reporter_name: str,
        reported_user_id: int | None,
        reported_name: str,
        reported_message_id: int | None,
        excerpt: str,
        reason: str,
        language: str,
        has_reply: bool,
        message_date: datetime | None = None,
        chat_type: str = "supergroup",
    ) -> ReportCase:
        strings = catalog(language)
        if not has_reply or reported_user_id is None:
            return ReportCase(ack=strings.REPORT_NEED_REPLY)

        reported = await self._users.get(reported_user_id)
        opted_out = bool(reported and reported.opted_out)
        clipped = (excerpt or "")[:EXCERPT_LIMIT]
        analysis: dict[str, Any] | None = None
        triage_called = False
        if not opted_out and self._triage is not None:
            triage_called = True
            try:
                analysis = await self._triage.classify(
                    text=clipped,
                    reason=reason or "",
                    deps=AgentDeps(
                        chat_id=chat_id,
                        user_id=reported_user_id,
                        chat_type=chat_type,
                        language=language,
                    ),
                )
            except Exception as exc:
                logger.warning("Report triage failed: %s", type(exc).__name__)
                analysis = None
                triage_called = True

        report = await self._moderation.create_report(
            chat_id=chat_id,
            thread_id=thread_id,
            reporter_user_id=reporter_id,
            reported_user_id=reported_user_id,
            reported_message_id=reported_message_id,
            reason=reason or None,
            reported_excerpt=clipped,
            reported_opted_out=opted_out,
            analysis=analysis,
        )
        staff_text, screen, verbs = await self._staff_screen(
            report,
            reporter_name=reporter_name,
            reported_name=reported_name,
            message_date=message_date,
            reported_username=reported.username if reported else None,
        )
        return ReportCase(
            ack=strings.REPORT_ACK,
            undelivered_ack=strings.REPORT_UNDELIVERED,
            report_id=report.id,
            staff_text=staff_text,
            screen=screen,
            moderation_chat_id=self._config.moderation_chat_id,
            reported_user_id=reported_user_id,
            forward=reported_message_id is not None,
            forward_message_id=reported_message_id,
            triage_called=triage_called and not opted_out,
            buttons=verbs,
        )

    async def remember_posted(
        self,
        *,
        report_id: int,
        chat_id: int,
        message_id: int,
        user_id: int,
    ) -> None:
        await self._moderation.set_staff_message(report_id, chat_id, message_id)
        if self._privacy is not None:
            await self._privacy.record_copy(
                chat_id=chat_id,
                message_id=message_id,
                user_id=user_id,
                kind="staff_copy",
            )

    async def remember_forward(
        self,
        *,
        chat_id: int,
        message_id: int,
        user_id: int,
    ) -> None:
        if self._privacy is not None:
            await self._privacy.record_copy(
                chat_id=chat_id,
                message_id=message_id,
                user_id=user_id,
                kind="staff_copy",
            )

    async def open_flood_case(
        self,
        *,
        chat_id: int,
        thread_id: int,
        reported_user_id: int,
        reported_name: str,
        reported_message_id: int | None,
        excerpt: str,
        message_count: int,
        message_date: datetime | None = None,
        reported_username: str | None = None,
        bot_user_id: int = 0,
        chat_type: str = "supergroup",
    ) -> ReportCase:
        """Open a Support/moderation case for group flood (Block / No / Delete)."""
        _ = chat_type
        strings = catalog("uk")
        clipped = (excerpt or "")[:EXCERPT_LIMIT]
        analysis = {
            "verdict": "spam",
            "severity": "medium",
            "summary": "flood",
            "suggested_action": "block_user",
            "flood_count": int(message_count),
            "flood_window_seconds": int(FLOOD_WINDOW.total_seconds()),
        }
        report = await self._moderation.create_report(
            chat_id=chat_id,
            thread_id=thread_id,
            reporter_user_id=bot_user_id or 0,
            reported_user_id=reported_user_id,
            reported_message_id=reported_message_id,
            reason=strings.FLOOD_REASON,
            reported_excerpt=clipped,
            reported_opted_out=False,
            analysis=analysis,
        )
        staff_text, screen, verbs = await self._support_block_screen(
            report,
            case_kind="flood",
            body=self._flood_body(report, reported_name=reported_name, message_count=message_count),
            message_date=message_date,
            reported_username=reported_username,
        )
        return ReportCase(
            ack="",
            report_id=report.id,
            staff_text=staff_text,
            screen=screen,
            moderation_chat_id=self._config.moderation_chat_id,
            reported_user_id=reported_user_id,
            forward=reported_message_id is not None,
            forward_message_id=reported_message_id,
            triage_called=False,
            buttons=verbs,
        )

    async def open_mention_review_case(
        self,
        *,
        chat_id: int,
        thread_id: int,
        reporter_id: int,
        reporter_name: str,
        reported_user_id: int,
        reported_name: str,
        reported_message_id: int | None,
        excerpt: str,
        reason: str = "",
        language: str = "uk",
        message_date: datetime | None = None,
        reported_username: str | None = None,
        chat_type: str = "supergroup",
    ) -> ReportCase:
        """Manual /moderate review → triage + Support Block/No/Delete case."""
        strings = catalog(language)
        reported = await self._users.get(reported_user_id)
        opted_out = bool(reported and reported.opted_out)
        username = reported_username or (reported.username if reported else None)
        clipped = (excerpt or "")[:EXCERPT_LIMIT]
        analysis: dict[str, Any] | None = None
        triage_called = False
        if not opted_out and self._triage is not None:
            triage_called = True
            try:
                analysis = await self._triage.classify(
                    text=clipped,
                    reason=reason or strings.REVIEW_REASON,
                    deps=AgentDeps(
                        chat_id=chat_id,
                        user_id=reported_user_id,
                        chat_type=chat_type,
                        language=language,
                    ),
                )
            except Exception as exc:
                logger.warning("Mention review triage failed: %s", type(exc).__name__)
                analysis = None
        report = await self._moderation.create_report(
            chat_id=chat_id,
            thread_id=thread_id,
            reporter_user_id=reporter_id,
            reported_user_id=reported_user_id,
            reported_message_id=reported_message_id,
            reason=reason or strings.REVIEW_REASON,
            reported_excerpt=clipped,
            reported_opted_out=opted_out,
            analysis=analysis,
        )
        body = self._review_body(
            report,
            reporter_name=reporter_name,
            reported_name=reported_name,
            analysis=analysis,
            opted_out=opted_out,
        )
        staff_text, screen, verbs = await self._support_block_screen(
            report,
            case_kind="mention_review",
            body=body,
            message_date=message_date,
            reported_username=username,
        )
        return ReportCase(
            ack=strings.REVIEW_ACK,
            undelivered_ack=strings.REVIEW_UNDELIVERED,
            report_id=report.id,
            staff_text=staff_text,
            screen=screen,
            moderation_chat_id=self._config.moderation_chat_id,
            reported_user_id=reported_user_id,
            forward=reported_message_id is not None,
            forward_message_id=reported_message_id,
            triage_called=triage_called and not opted_out,
            buttons=verbs,
        )

    def _link_line(self, report: Report) -> str:
        strings = catalog("uk")
        if report.reported_message_id is not None:
            url = telegram_deep_link(report.chat_id, report.reported_message_id)
            return strings.FLOOD_LINK.format(url=escape(url))
        return strings.FLOOD_NO_LINK

    def _flood_body(
        self,
        report: Report,
        *,
        reported_name: str,
        message_count: int,
    ) -> str:
        strings = catalog("uk")
        return strings.FLOOD_STAFF.format(
            reported=escape(reported_name or str(report.reported_user_id)),
            count=int(message_count or FLOOD_THRESHOLD),
            window=int(FLOOD_WINDOW.total_seconds()),
            chat_id=int(report.chat_id),
            report_id=int(report.id),
            link_line=self._link_line(report),
            excerpt=escape(report.reported_excerpt or "—"),
        )

    def _review_body(
        self,
        report: Report,
        *,
        reporter_name: str,
        reported_name: str,
        analysis: dict[str, Any] | None,
        opted_out: bool,
    ) -> str:
        strings = catalog("uk")
        lines = [
            strings.REVIEW_STAFF.format(
                reporter=escape(reporter_name or str(report.reporter_user_id)),
                reported=escape(reported_name or str(report.reported_user_id)),
                chat_id=int(report.chat_id),
                report_id=int(report.id),
                link_line=self._link_line(report),
                excerpt=escape(report.reported_excerpt or "—"),
            )
        ]
        if opted_out:
            lines.append(strings.REPORT_OPTED_OUT)
            lines.append(strings.REPORT_TRIAGE_SKIPPED)
        elif analysis:
            lines.append(
                strings.REPORT_TRIAGE.format(
                    verdict=escape(str(analysis.get("verdict") or "—")),
                    severity=escape(str(analysis.get("severity") or "—")),
                    summary=escape(str(analysis.get("summary") or "—")),
                    action=escape(str(analysis.get("suggested_action") or "—")),
                )
            )
            keyword = str(analysis.get("keyword") or "").strip()
            if keyword:
                lines.append(strings.REPORT_KEYWORD.format(keyword=escape(keyword)))
        return "\n".join(lines)

    async def _support_block_screen(
        self,
        report: Report,
        *,
        case_kind: str,
        body: str,
        message_date: datetime | None,
        reported_username: str | None,
    ) -> tuple[str, Screen, tuple[str, ...]]:
        """Shared Support keyboard: Block / No (+ Delete when allowed)."""
        strings = catalog("uk")
        can_delete = await self._can_delete(report, message_date)
        if can_delete:
            text = f"{body}\n\n{strings.REPORT_DELETE_AVAILABLE}"
        else:
            text = f"{body}\n\n{strings.REPORT_DELETE_UNAVAILABLE}"

        expires = datetime.now(timezone.utc) + ACTION_TTL
        payload_base = {
            "report_id": report.id,
            "language": "uk",
            "keyword": "",
            "kind": case_kind,
            "reported_username": reported_username,
            "message_date": message_date.isoformat() if message_date is not None else None,
            "case_text": text,
        }
        buttons: list[Button] = []
        verbs: list[str] = []

        async def add_button(label: str, verb: str, action: str) -> None:
            stored = await self._pending.add(
                kind="report_action",
                chat_id=self._config.moderation_chat_id,
                owner_user_id=None,
                expires_at=expires,
                payload={**payload_base, "action": action},
            )
            buttons.append(Button(label, callback_data(stored.id, verb)))
            verbs.append(action)

        await add_button(strings.FLOOD_BLOCK, "block", "flood_block")
        await add_button(strings.FLOOD_NO, "dismiss", "dismiss")
        if can_delete:
            await add_button(strings.REPORT_DELETE, "delete", "delete")

        rows: list[tuple[Button, ...]] = []
        row: list[Button] = []
        for button in buttons:
            row.append(button)
            if len(row) == 2:
                rows.append(tuple(row))
                row = []
        if row:
            rows.append(tuple(row))
        return text, Screen(text=text, rows=tuple(rows), html=True), tuple(verbs)

    async def _can_delete(self, report: Report, message_date: datetime | None) -> bool:
        if report.reported_message_id is None:
            return False
        chat = await self._chats.get(report.chat_id)
        if chat is None or not chat.bot_is_admin or not chat.can_delete_messages:
            return False
        when = message_date
        if when is None:
            when = report.created_at
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - when <= DELETE_WINDOW

    async def _staff_screen(
        self,
        report: Report,
        *,
        reporter_name: str,
        reported_name: str,
        message_date: datetime | None,
        reported_username: str | None,
    ) -> tuple[str, Screen, tuple[str, ...]]:
        strings = catalog("uk")
        analysis = report.analysis or {}
        keyword = str(analysis.get("keyword") or "").strip()
        lines = [
            strings.REPORT_STAFF.format(
                reporter=escape(reporter_name or str(report.reporter_user_id)),
                reported=escape(reported_name or str(report.reported_user_id)),
                reason=escape(report.reason or "—"),
                excerpt=escape(report.reported_excerpt or "—"),
            ),
            "",
            f"<b>Чат:</b> <code>{int(report.chat_id)}</code>",
            f"<b>Справа:</b> <code>{int(report.id)}</code>",
        ]
        if report.reported_opted_out:
            lines.append(strings.REPORT_OPTED_OUT)
            lines.append(strings.REPORT_TRIAGE_SKIPPED)
        elif analysis:
            lines.append(
                strings.REPORT_TRIAGE.format(
                    verdict=escape(str(analysis.get("verdict") or "—")),
                    severity=escape(str(analysis.get("severity") or "—")),
                    summary=escape(str(analysis.get("summary") or "—")),
                    action=escape(str(analysis.get("suggested_action") or "—")),
                )
            )
        if keyword:
            lines.append(strings.REPORT_KEYWORD.format(keyword=escape(keyword)))
        can_delete = await self._can_delete(report, message_date)
        if can_delete:
            lines.append(strings.REPORT_DELETE_AVAILABLE)
        else:
            lines.append(strings.REPORT_DELETE_UNAVAILABLE)

        expires = datetime.now(timezone.utc) + ACTION_TTL
        payload_base = {
            "report_id": report.id,
            "language": "uk",
            "keyword": keyword,
            "reported_username": reported_username,
            "message_date": message_date.isoformat() if message_date is not None else None,
            "case_text": "\n".join(lines),
        }
        buttons: list[Button] = []
        verbs: list[str] = []

        async def add_button(label: str, verb: str, action: str) -> None:
            stored = await self._pending.add(
                kind="report_action",
                chat_id=self._config.moderation_chat_id,
                owner_user_id=None,
                expires_at=expires,
                payload={**payload_base, "action": action},
            )
            buttons.append(Button(label, callback_data(stored.id, verb)))
            verbs.append(action)

        await add_button(strings.REPORT_DISMISS, "dismiss", "dismiss")
        await add_button(strings.REPORT_WARN, "warn", "warn")
        if keyword:
            await add_button(strings.REPORT_BLOCK, "block", "block")
        if can_delete:
            await add_button(strings.REPORT_DELETE, "delete", "delete")

        rows: list[tuple[Button, ...]] = []
        row: list[Button] = []
        for button in buttons:
            row.append(button)
            if len(row) == 2:
                rows.append(tuple(row))
                row = []
        if row:
            rows.append(tuple(row))
        text = "\n".join(lines)
        return text, Screen(text=text, rows=tuple(rows), html=True), tuple(verbs)

    async def apply_staff_action(
        self,
        data: str | None,
        *,
        actor_id: int,
        actor_name: str,
        chat_id: int | None,
        language_code: str | None = None,
        delete_message: MessageDeleter | None = None,
        ban_user: UserBanner | None = None,
    ) -> CallbackOutcome:
        parsed = parse_callback(data)
        language = choose_language("", language_code=language_code)
        strings = catalog(language)
        if parsed is None:
            return CallbackOutcome()
        token, _verb = parsed
        action = await self._pending.get(token)
        if action is None or action.kind != "report_action":
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        if not self.is_moderator(actor_id):
            return CallbackOutcome(toast=strings.REPORT_NOT_MODERATOR, alert=True)
        if chat_id is None or chat_id != self._config.moderation_chat_id or action.chat_id != chat_id:
            return CallbackOutcome(toast=strings.REPORT_WRONG_CHAT, alert=True)
        if action.consumed_at is not None or action.expires_at <= datetime.now(timezone.utc):
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)

        report_id = int(action.payload.get("report_id") or 0)
        report = await self._moderation.get_report(report_id)
        if report is None:
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        if report.status != "open":
            return CallbackOutcome(toast=strings.REPORT_CLOSED, alert=True)

        kind = str(action.payload.get("action") or "")
        if kind == "delete":
            return await self._delete(
                report,
                action_payload=action.payload,
                actor_id=actor_id,
                actor_name=actor_name,
                language=language,
                delete_message=delete_message,
            )
        if kind == "warn":
            return await self._warn(report, action.payload, actor_id, actor_name, language)
        if kind == "block":
            return await self._block(report, action.payload, actor_id, actor_name, language)
        if kind == "flood_block":
            return await self._flood_block(
                report,
                action.payload,
                actor_id=actor_id,
                actor_name=actor_name,
                language=language,
                ban_user=ban_user,
            )
        if kind == "dismiss":
            return await self._dismiss(report, action.payload, actor_id, actor_name, language)
        return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)

    async def _finish(
        self,
        report: Report,
        payload: dict[str, Any],
        *,
        status: str,
        action: str,
        actor_id: int,
        actor_name: str,
        detail: str | None,
        language: str,
        note: str,
    ) -> CallbackOutcome:
        strings = catalog(language)
        closed = await self._moderation.close_if_open(report.id, status, resolved_by=actor_id)
        if closed is None:
            return CallbackOutcome(toast=strings.REPORT_CLOSED, alert=True)
        if action == "warn":
            username = payload.get("reported_username")
            await self._moderation.add_warn(
                chat_id=report.chat_id,
                user_id=report.reported_user_id,
                username=str(username) if username else None,
                reason=report.reason or "report",
                report_id=report.id,
                created_by=actor_id,
            )
        # Flood / mention-review "Block" bans or warns the user — not a keyword seed.
        support_user_block = str(payload.get("kind") or "") in {"flood", "mention_review"}
        if action == "block" and detail and not support_user_block:
            await self._moderation.add_keyword(detail, added_by=actor_id)
        await self._moderation.add_action(
            report_id=report.id,
            action=action,
            actor_user_id=actor_id,
            detail=detail,
        )
        base = str(payload.get("case_text") or "")
        text = (
            f"{base}\n\n"
            f"{note}\n"
            f"{strings.REPORT_ACTED.format(name=escape(actor_name or str(actor_id)), actor_id=int(actor_id))}"
        )
        return CallbackOutcome(
            edit=Screen(text=text, rows=(), html=True),
            changed=True,
            toast=strings.REPORT_DONE,
        )

    async def _dismiss(
        self,
        report: Report,
        payload: dict[str, Any],
        actor_id: int,
        actor_name: str,
        language: str,
    ) -> CallbackOutcome:
        strings = catalog(language)
        return await self._finish(
            report,
            payload,
            status="dismissed",
            action="dismiss",
            actor_id=actor_id,
            actor_name=actor_name,
            detail=None,
            language=language,
            note=strings.REPORT_DISMISSED,
        )

    async def _warn(
        self,
        report: Report,
        payload: dict[str, Any],
        actor_id: int,
        actor_name: str,
        language: str,
    ) -> CallbackOutcome:
        strings = catalog(language)
        count = await self._moderation.count_warns(report.chat_id, report.reported_user_id) + 1
        return await self._finish(
            report,
            payload,
            status="warned",
            action="warn",
            actor_id=actor_id,
            actor_name=actor_name,
            detail=report.reason,
            language=language,
            note=strings.REPORT_WARNED.format(count=count),
        )

    async def _block(
        self,
        report: Report,
        payload: dict[str, Any],
        actor_id: int,
        actor_name: str,
        language: str,
    ) -> CallbackOutcome:
        strings = catalog(language)
        keyword = str(payload.get("keyword") or "").strip().lower()
        if not keyword:
            return CallbackOutcome(toast=strings.REPORT_NO_KEYWORD, alert=True)
        return await self._finish(
            report,
            payload,
            status="blocked",
            action="block",
            actor_id=actor_id,
            actor_name=actor_name,
            detail=keyword,
            language=language,
            note=strings.REPORT_BLOCKED.format(keyword=escape(keyword)),
        )

    async def _flood_block(
        self,
        report: Report,
        payload: dict[str, Any],
        *,
        actor_id: int,
        actor_name: str,
        language: str,
        ban_user: UserBanner | None,
    ) -> CallbackOutcome:
        strings = catalog(language)
        banned = False
        if ban_user is not None:
            try:
                banned = await ban_user(report.chat_id, report.reported_user_id)
            except Exception as exc:
                logger.info("Flood ban failed: %s", type(exc).__name__)
                banned = False
        username = payload.get("reported_username")
        await self._moderation.add_warn(
            chat_id=report.chat_id,
            user_id=report.reported_user_id,
            username=str(username) if username else None,
            reason=report.reason or strings.FLOOD_REASON,
            report_id=report.id,
            created_by=actor_id,
        )
        note = strings.FLOOD_BLOCKED if banned else strings.FLOOD_BLOCKED_WARN_ONLY
        return await self._finish(
            report,
            payload,
            status="blocked",
            action="block",
            actor_id=actor_id,
            actor_name=actor_name,
            detail="flood_ban" if banned else "flood_warn",
            language=language,
            note=note,
        )

    async def _delete(
        self,
        report: Report,
        action_payload: dict[str, Any],
        *,
        actor_id: int,
        actor_name: str,
        language: str,
        delete_message: MessageDeleter | None,
    ) -> CallbackOutcome:
        strings = catalog(language)
        raw_date = action_payload.get("message_date")
        message_date = None
        if isinstance(raw_date, str) and raw_date:
            try:
                message_date = datetime.fromisoformat(raw_date)
            except ValueError:
                message_date = None
        if not await self._can_delete(report, message_date):
            return CallbackOutcome(toast=strings.REPORT_DELETE_DENIED, alert=True)
        if report.reported_message_id is None or delete_message is None:
            return CallbackOutcome(toast=strings.REPORT_DELETE_FAILED, alert=True)
        try:
            deleted = await delete_message(report.chat_id, report.reported_message_id)
        except Exception as exc:
            logger.info("Reported message delete failed: %s", type(exc).__name__)
            deleted = False
        if not deleted:
            return CallbackOutcome(toast=strings.REPORT_DELETE_FAILED, alert=True)
        return await self._finish(
            report,
            action_payload,
            status="deleted",
            action="delete",
            actor_id=actor_id,
            actor_name=actor_name,
            detail=None,
            language=language,
            note=strings.REPORT_DELETED,
        )
