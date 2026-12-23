"""Watch setup, scheduled research, delivery, and task management."""

from __future__ import annotations

import hashlib
import html
import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from yuko.agents.deps import AgentDeps
from yuko.agents.research import ResearchReport, ResearchReporter
from yuko.domain.text_limits import PlainTextSplitter, telegram_length
from yuko.domain.turn import TurnRequest, TurnResult
from yuko.domain.view import Button, CallbackOutcome, Screen, TelegramCopy
from yuko.domain.watch import WatchPrompt, WatchTask
from yuko.i18n import catalog
from yuko.integrations.anime import AnimeLookup
from yuko.integrations.web_search import WebSearch
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.repositories.users import UserRepository
from yuko.repositories.watch_tasks import WatchTaskRepository
from yuko.services.language import detect_language
from yuko.services.memory import callback_data
from yuko.services.ops import OpsService, safe_error_detail

logger = logging.getLogger(__name__)

DEFAULT_TIMEZONE = "Europe/Kyiv"
DEFAULT_HOUR = 10
ACTION_TTL = timedelta(days=1)
FAILURE_LIMIT = 3
REPORT_LIMIT = 3900
REPORT_TITLE_LIMIT = 256

GENERIC_NAMES = {
    "anime",
    "аніме",
    "аниме",
    "manga",
    "манга",
    "news",
    "новини",
    "новости",
    "something",
    "щось",
    "це",
    "this",
    "that",
    "it",
    "series",
    "серіал",
    "show",
    "title",
    "тайтл",
    "тема",
    "topic",
}

PUBLIC_MARKERS = (
    "для групи",
    "для всіх",
    "для всех",
    "публічно",
    "публічне",
    "у групі",
    "в групі",
    "в группе",
    "for the group",
    "for everyone",
    "publicly",
    "public watch",
    "in the group",
    "for us",
    "group watch",
    "всім у групі",
)

WEEKLY_MARKERS = (
    "weekly",
    "every week",
    "each week",
    "once a week",
    "щотижня",
    "щотиждень",
    "раз на тиждень",
    "кожного тижня",
    "каждую неделю",
)
MONTHLY_MARKERS = (
    "monthly",
    "every month",
    "each month",
    "once a month",
    "щомісяця",
    "щомісяць",
    "раз на місяць",
    "кожного місяця",
    "каждый месяц",
)

ANIME_MARKERS = ("anime", "аніме", "аниме", "manga", "манга", "серіал", "тайтл")
NEWS_MARKERS = ("news", "новин", "новост", "updates", "оновлен")


class WatchSender(Protocol):
    async def send_html(self, chat_id: int, thread_id: int, text: str) -> int: ...


@dataclass(frozen=True, slots=True)
class DeliveryAttempt:
    chat_id: int
    message_id: int | None
    error: str | None = None


def escape(value: str) -> str:
    return html.escape(value or "", quote=False)


def is_fuzzy(query: str | None, ambiguous: bool = False) -> bool:
    if ambiguous:
        return True
    text = " ".join((query or "").lower().split())
    if not text or len(text) < 3:
        return True
    if text in GENERIC_NAMES:
        return True
    words = text.split()
    if len(words) <= 2 and any(word in GENERIC_NAMES for word in words) and len(words) == 1:
        return True
    return False


def wants_public_group(text: str, chat_type: str) -> bool:
    if chat_type not in {"group", "supergroup"}:
        return False
    lower = (text or "").lower()
    return any(marker in lower for marker in PUBLIC_MARKERS)


def parse_cadence(text: str) -> str | None:
    lower = " ".join((text or "").lower().split())
    if not lower:
        return None
    if any(marker in lower for marker in WEEKLY_MARKERS) or lower in {"week", "тиждень", "тижня"}:
        return "weekly"
    if any(marker in lower for marker in MONTHLY_MARKERS) or lower in {"month", "місяць", "місяця"}:
        return "monthly"
    return None


def subject_kind_for(text: str, query: str | None) -> str:
    blob = f"{text or ''} {query or ''}".lower()
    if any(marker in blob for marker in NEWS_MARKERS) and not any(marker in blob for marker in ANIME_MARKERS):
        return "news"
    if any(marker in blob for marker in ANIME_MARKERS):
        return "anime"
    return "custom"


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name or DEFAULT_TIMEZONE)
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def _add_month(local: datetime) -> datetime:
    month = local.month + 1
    year = local.year + (1 if month > 12 else 0)
    month = 1 if month > 12 else month
    day = min(local.day, 28)
    return local.replace(year=year, month=month, day=day)


def next_run_at(
    cadence: str,
    tz_name: str,
    local_hour: int,
    *,
    after: datetime,
    first: bool = False,
) -> datetime:
    """Next local hour for the cadence, returned as UTC."""
    zone = _zone(tz_name)
    moment = after if after.tzinfo else after.replace(tzinfo=timezone.utc)
    local = moment.astimezone(zone)
    hour = local_hour if 0 <= local_hour <= 23 else DEFAULT_HOUR
    candidate = local.replace(hour=hour, minute=0, second=0, microsecond=0)
    if first:
        if candidate <= local:
            candidate = candidate + timedelta(days=1)
            candidate = candidate.replace(hour=hour, minute=0, second=0, microsecond=0)
        return candidate.astimezone(timezone.utc)
    if cadence == "monthly":
        candidate = _add_month(candidate)
        candidate = candidate.replace(hour=hour, minute=0, second=0, microsecond=0)
    else:
        candidate = candidate + timedelta(days=7)
        candidate = candidate.replace(hour=hour, minute=0, second=0, microsecond=0)
    return candidate.astimezone(timezone.utc)


def report_hash(report: ResearchReport) -> str:
    raw = "\n".join(
        [
            " ".join((report.title or "").split()),
            " ".join((report.findings or "").split()),
            "\n".join(report.sources),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def format_report(report: ResearchReport, *, short: bool = False) -> str:
    """Report HTML whose visible text fits ``REPORT_LIMIT``; plain parts are cut before escaping."""
    plain = PlainTextSplitter()
    title = plain.fit(report.title or "", REPORT_TITLE_LIMIT)
    findings = report.findings or ""
    if short and len(findings) > 400:
        findings = findings[:400].rstrip() + "…"
    sources = [] if short else [str(source or "").strip() for source in report.sources[:6]]
    sources = [text for text in sources if text]
    used = sum(telegram_length(text) + 1 for text in (title, *sources))
    findings = plain.fit(findings, max(REPORT_LIMIT - used, 0))
    lines = [f"<b>{escape(title)}</b>", escape(findings)]
    for text in sources:
        if text.startswith("http://") or text.startswith("https://"):
            href = html.escape(text, quote=True)
            lines.append(f'<a href="{href}">{escape(text)}</a>')
        else:
            lines.append(escape(text))
    return "\n".join(line for line in lines if line)


def delivery_place(task: WatchTask, language: str) -> str:
    strings = catalog(language)
    if task.visibility == "group":
        return strings.WATCH_PLACE_GROUP
    if task.origin == "group":
        return strings.WATCH_PLACE_DM_FROM_GROUP
    return strings.WATCH_PLACE_DM


class WatchService:
    def __init__(
        self,
        watches: WatchTaskRepository,
        pending: PendingActionRepository,
        research: ResearchReporter,
        *,
        anime: AnimeLookup | None = None,
        web: WebSearch | None = None,
        users: UserRepository | None = None,
        ops: OpsService | None = None,
        sender: WatchSender | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._watches = watches
        self._pending = pending
        self._research = research
        self._anime = anime
        self._web = web
        self._users = users
        self._ops = ops
        self._sender = sender
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def set_sender(self, sender: WatchSender) -> None:
        self._sender = sender

    async def start(
        self,
        request: TurnRequest,
        *,
        query: str | None,
        ambiguous: bool,
        language: str,
    ) -> TurnResult:
        public = wants_public_group(request.text, request.chat_type)
        origin = "private" if request.chat_type == "private" else "group"
        visibility = "group" if public else "private"
        if visibility == "group":
            chat_id = request.chat_id
            thread_id = request.thread_id
        elif origin == "group":
            chat_id = request.user_id
            thread_id = 0
        else:
            chat_id = request.chat_id
            thread_id = 0
        subject_query = (query or request.text or "").strip()
        kind = subject_kind_for(request.text, subject_query)
        candidates = await self._candidates(subject_query, kind)
        fuzzy = is_fuzzy(subject_query, ambiguous) or self._needs_choice(subject_query, candidates, ambiguous)
        status = "awaiting_clarification" if fuzzy else "awaiting_schedule"
        locked_subject = None if fuzzy else self._locked_subject(subject_query, candidates)
        task = await self._watches.create(
            owner_user_id=request.user_id,
            chat_id=chat_id,
            origin_chat_id=request.chat_id,
            origin=origin,
            visibility=visibility,
            raw_request=request.text,
            status=status,
            thread_id=thread_id,
            subject=locked_subject,
            subject_kind=kind,
            query=locked_subject or subject_query,
            candidates=candidates if fuzzy else None,
            timezone=DEFAULT_TIMEZONE,
            local_hour=DEFAULT_HOUR,
        )
        ui_chat = request.chat_id
        ui_thread = request.thread_id
        if fuzzy:
            prompt = await self._clarification_prompt(task, language, ui_chat, ui_thread, candidates)
        else:
            prompt = await self._schedule_prompt(task, language, ui_chat, ui_thread)
        prompt = self._with_group_privacy(task, prompt, language)
        return TurnResult(
            kind="watch",
            messages=(),
            chat_id=request.chat_id,
            thread_id=request.thread_id,
            user_id=request.user_id,
            language=language,
            steps=("watch_create",),
            chat_type=request.chat_type,
            watch_prompt=prompt,
            screen=prompt.screen,
        )

    def group_setup_notice(self, language: str, task_id: int) -> Screen:
        strings = catalog(language)
        return Screen(
            text=strings.WATCH_GROUP_SETUP,
            deep_link_payload=f"watch_{task_id}",
            deep_link_label=strings.WATCH_OPEN_DM,
        )

    async def bind_prompts(
        self,
        button_ids: tuple[str, ...],
        message_id: int,
        reply_id: str | None = None,
        reply_message_id: int | None = None,
    ) -> None:
        for action_id in button_ids:
            await self._pending.set_prompt_message_id(action_id, message_id)
        if reply_id and reply_message_id is not None:
            await self._pending.set_prompt_message_id(reply_id, reply_message_id)
        elif reply_id:
            await self._pending.set_prompt_message_id(reply_id, message_id)

    async def relocate_prompts(self, action_ids: tuple[str, ...], chat_id: int) -> None:
        await self._pending.relocate(list(action_ids), chat_id, 0)

    async def handle_reply(self, request: TurnRequest, action, language: str) -> TurnResult:
        task_id = int(action.payload.get("task_id") or 0)
        task = await self._watches.get(task_id)
        if task is None or task.owner_user_id != request.user_id:
            return self._text_result(request, language, catalog(language).WATCH_MISSING)
        if task.status == "cancelled":
            return self._text_result(request, language, catalog(language).WATCH_MISSING)
        await self._pending.consume_if_owner(action.id, request.user_id)
        text = (request.text or "").strip()
        ui_chat = request.chat_id
        ui_thread = request.thread_id
        if action.kind == "watch_schedule" or task.status == "awaiting_schedule":
            cadence = parse_cadence(text)
            if cadence is None:
                prompt = await self._schedule_prompt(task, language, ui_chat, ui_thread, retry=True)
                return self._prompt_result(request, language, prompt, task)
            updated = await self._store_cadence(task, cadence)
            prompt = await self._confirm_prompt(updated, language, ui_chat, ui_thread)
            return self._prompt_result(request, language, prompt, updated)
        if task.status != "awaiting_clarification":
            return self._text_result(request, language, catalog(language).CALLBACK_EXPIRED)
        if not text:
            prompt = await self._clarification_prompt(
                task, language, ui_chat, ui_thread, list(task.candidates or [])
            )
            return self._prompt_result(request, language, prompt, task)
        kind = task.subject_kind or subject_kind_for(task.raw_request, text)
        candidates = await self._candidates(text, kind)
        if is_fuzzy(text) or self._needs_choice(text, candidates, False):
            updated = replace(
                task,
                status="awaiting_clarification",
                subject=None,
                query=text,
                subject_kind=kind,
                candidates=candidates,
            )
            await self._watches.save(updated)
            prompt = await self._clarification_prompt(updated, language, ui_chat, ui_thread, candidates)
            return self._prompt_result(request, language, prompt, updated)
        subject = self._locked_subject(text, candidates)
        updated = replace(
            task,
            status="awaiting_schedule",
            subject=subject,
            query=subject,
            subject_kind=kind,
            candidates=None,
        )
        await self._watches.save(updated)
        await self._close_clarification_actions(task.owner_user_id, task.id)
        prompt = await self._schedule_prompt(updated, language, ui_chat, ui_thread)
        return self._prompt_result(request, language, prompt, updated)

    async def handle_callback(
        self,
        *,
        kind: str,
        verb: str,
        payload: dict[str, Any],
        actor_id: int,
        language: str,
        chat_id: int,
        thread_id: int,
    ) -> CallbackOutcome:
        strings = catalog(language)
        if kind in {"task_pause", "task_resume", "task_cancel"}:
            return await self._task_action(kind, verb, payload, actor_id, language, chat_id, thread_id)
        task = await self._watches.get(int(payload.get("task_id") or 0))
        if task is None or task.owner_user_id != actor_id:
            return CallbackOutcome(toast=strings.WATCH_MISSING, alert=True)
        if kind == "watch_candidate":
            if task.status != "awaiting_clarification":
                return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
            if verb == "pick":
                subject = str(payload.get("subject") or "").strip()
                if not subject:
                    return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
                updated = replace(
                    task,
                    status="awaiting_schedule",
                    subject=subject,
                    query=str(payload.get("query") or subject),
                    candidates=None,
                )
                await self._watches.save(updated)
                stale = await self.stale_force_reply_copies(
                    user_id=actor_id, chat_id=chat_id, task_id=task.id
                )
                await self._close_clarification_actions(actor_id, task.id)
                prompt = await self._schedule_prompt(updated, language, chat_id, thread_id)
                outcome = self._callback_prompt(prompt)
                if stale:
                    return replace(outcome, copies_to_delete=stale)
                return outcome
            if verb == "type":
                prompt = await self._clarification_prompt(
                    task, language, chat_id, thread_id, list(task.candidates or []), reply_only=True
                )
                return self._callback_prompt(prompt, edit=Screen(text=strings.WATCH_TYPE_NAME))
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        if kind == "watch_schedule" and verb in {"week", "month"}:
            cadence = "weekly" if verb == "week" else "monthly"
            stale = await self.stale_force_reply_copies(
                user_id=actor_id, chat_id=chat_id, task_id=task.id
            )
            updated = await self._store_cadence(task, cadence)
            prompt = await self._confirm_prompt(updated, language, chat_id, thread_id)
            outcome = self._callback_prompt(prompt)
            if stale:
                return replace(outcome, copies_to_delete=stale)
            return outcome
        if kind == "watch_confirm" and verb == "yes":
            saved = await self._activate(task)
            note = strings.WATCH_SAVED.format(
                subject=escape(saved.subject or ""),
                cadence=self._cadence_label(saved.cadence, language),
                place=escape(delivery_place(saved, language)),
            )
            outcome = CallbackOutcome(edit=Screen(text=note), changed=True, toast=strings.WATCH_SAVED_TOAST)
            if saved.visibility == "private" and saved.origin == "group":
                return CallbackOutcome(
                    edit=Screen(text=note),
                    changed=True,
                    toast=strings.WATCH_SAVED_TOAST,
                    notice_chat_id=saved.origin_chat_id,
                    notice_text=strings.WATCH_SAVED_GROUP,
                    notice_thread_id=0,
                )
            return outcome
        if kind == "watch_confirm" and verb == "no":
            await self._watches.save(replace(task, status="cancelled", next_run_at=None, locked_until=None))
            return CallbackOutcome(edit=Screen(text=strings.WATCH_CANCELLED), changed=True)
        return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)

    async def tasks_screen(
        self,
        *,
        user_id: int,
        chat_id: int,
        thread_id: int,
        language: str,
    ) -> Screen:
        strings = catalog(language)
        tasks = [
            task
            for task in await self._watches.list_for_owner(user_id)
            if task.status != "cancelled" and task.owner_user_id == user_id
        ]
        if not tasks:
            return Screen(text=f"<b>{strings.TASKS_TITLE}</b>\n\n{strings.TASKS_EMPTY}")
        lines = [f"<b>{strings.TASKS_TITLE}</b>", ""]
        rows: list[tuple[Button, ...]] = []
        for index, task in enumerate(tasks, start=1):
            subject = escape(task.subject or task.query or task.raw_request)
            status = self._status_label(task.status, language)
            bits = [f"{index}. {subject}", escape(status)]
            if task.cadence:
                bits.append(escape(self._cadence_label(task.cadence, language)))
            lines.append(" · ".join(bits))
            if task.last_error:
                lines.append(strings.TASKS_LAST_ERROR.format(error=escape(task.last_error)))
            buttons: list[Button] = []
            if task.status == "active":
                action = await self._task_button(
                    "task_pause", user_id, chat_id, thread_id, task.id, language, "pause"
                )
                buttons.append(
                    Button(strings.TASKS_PAUSE_N.format(n=index), callback_data(action, "pause"))
                )
            if task.status in {"paused", "failed"}:
                action = await self._task_button(
                    "task_resume", user_id, chat_id, thread_id, task.id, language, "resume"
                )
                buttons.append(
                    Button(strings.TASKS_RESUME_N.format(n=index), callback_data(action, "resume"))
                )
            if task.status in {
                "active",
                "paused",
                "failed",
                "awaiting_clarification",
                "awaiting_schedule",
                "awaiting_confirm",
                "draft",
            }:
                action = await self._task_button(
                    "task_cancel", user_id, chat_id, thread_id, task.id, language, "ask"
                )
                buttons.append(
                    Button(
                        strings.TASKS_CANCEL_N.format(n=index),
                        callback_data(action, "ask"),
                        style="danger",
                    )
                )
            if buttons:
                rows.append(tuple(buttons))
        return Screen(text="\n".join(lines), rows=tuple(rows))

    async def stale_force_reply_copies(
        self,
        *,
        user_id: int,
        chat_id: int,
        task_id: int | None = None,
    ) -> tuple[TelegramCopy, ...]:
        """Force-reply setup prompts left after a button tap or when opening /tasks."""
        found: list[TelegramCopy] = []
        seen: set[tuple[int, int]] = set()
        for action in await self._pending.list_open_for_owner(user_id):
            if action.kind not in {"watch_schedule", "watch_candidate"}:
                continue
            if not action.payload.get("reply"):
                continue
            if action.chat_id != chat_id:
                continue
            if task_id is not None and int(action.payload.get("task_id") or 0) != task_id:
                continue
            message_id = action.prompt_message_id
            if message_id is None:
                continue
            key = (action.chat_id, int(message_id))
            if key in seen:
                continue
            seen.add(key)
            found.append(TelegramCopy(chat_id=action.chat_id, message_id=int(message_id)))
        return tuple(found)

    def group_tasks_notice(self, language: str) -> Screen:
        strings = catalog(language)
        return Screen(
            text=strings.TASKS_GROUP_NOTICE,
            deep_link_payload="tasks",
            deep_link_label=strings.TASKS_OPEN_DM,
        )

    async def continue_setup(self, task_id: int, user_id: int, chat_id: int, language: str) -> WatchPrompt | None:
        task = await self._watches.get(task_id)
        if task is None or task.owner_user_id != user_id or task.status == "cancelled":
            return None
        if task.status == "awaiting_clarification":
            prompt = await self._clarification_prompt(task, language, chat_id, 0, list(task.candidates or []))
        elif task.status == "awaiting_schedule":
            prompt = await self._schedule_prompt(task, language, chat_id, 0)
        elif task.status == "awaiting_confirm":
            prompt = await self._confirm_prompt(task, language, chat_id, 0)
        else:
            return None
        return self._with_group_privacy(task, prompt, language)

    async def task_screen(self, task_id: int, user_id: int, chat_id: int, language: str) -> Screen | None:
        task = await self._watches.get(task_id)
        if task is None or task.owner_user_id != user_id:
            return None
        return await self.tasks_screen(user_id=user_id, chat_id=chat_id, thread_id=0, language=language)

    async def run_due(self) -> list[int]:
        claimed = await self._watches.claim_due(limit=5)
        finished: list[int] = []
        for task in claimed:
            try:
                await self.run_task(task)
            except Exception as exc:
                logger.warning("Watch task %s failed: %s", task.id, type(exc).__name__)
                if self._ops is not None:
                    await self._ops.publish(await self._ops.maintenance_error("watch_run", exc, chat_id=task.chat_id))
            finished.append(task.id)
        return finished

    async def run_task(self, task: WatchTask) -> str:
        await self._watches.extend_lease(task.id)
        language = detect_language(task.raw_request) or "uk"
        if self._users is not None:
            user = await self._users.get(task.owner_user_id)
            if user and user.preferred_language in {"uk", "en"} and detect_language(task.raw_request) is None:
                language = user.preferred_language
        previous = await self._watches.latest_summary(task.id)
        try:
            context = await self._prefetch(task)
            report = await self._research.research(
                subject=task.subject or task.query or task.raw_request,
                query=task.query or task.subject or task.raw_request,
                subject_kind=task.subject_kind or "custom",
                language=language,
                context=context,
                previous_summary=previous,
                public=task.visibility == "group",
                deps=AgentDeps(
                    chat_id=task.chat_id,
                    user_id=task.owner_user_id,
                    chat_type="supergroup" if task.visibility == "group" else "private",
                    language=language,
                ),
            )
        except Exception as exc:
            return await self._record_failure(task, "failed", safe_error_detail(exc), undeliverable=False)

        digest = report_hash(report)
        unchanged = (not report.changed) or (
            task.last_result_hash is not None and task.last_result_hash == digest
        )
        if unchanged:
            await self._watches.add_run(
                task_id=task.id,
                status="unchanged",
                result_summary=report.findings,
                result_hash=digest,
            )
            await self._finish_success(task, digest, delivered=False)
            logger.info("Watch task %s unchanged", task.id)
            return "unchanged"

        if self._sender is None:
            return await self._record_failure(task, "failed", "delivery unavailable", undeliverable=False)

        public = task.visibility == "group"
        body = format_report(report, short=public)
        try:
            message_id = await self._deliver(task.chat_id, task.thread_id, body, report, short=public)
        except Exception as exc:
            return await self._undeliverable(task, report, digest, safe_error_detail(exc))

        if public:
            detail = format_report(report, short=False)
            if detail != body:
                try:
                    await self._deliver(task.owner_user_id, 0, detail, report, short=False)
                except Exception:
                    logger.info("Watch task %s detail stayed in the group post", task.id)

        await self._watches.add_run(
            task_id=task.id,
            status="ok",
            result_summary=report.findings,
            result_hash=digest,
            delivered_message_id=message_id,
        )
        await self._finish_success(task, digest, delivered=True)
        logger.info("Watch task %s delivered", task.id)
        return "ok"

    async def _deliver(self, chat_id: int, thread_id: int, body: str, report: ResearchReport, *, short: bool) -> int:
        sender = self._sender
        if sender is None:
            raise RuntimeError("delivery unavailable")
        send_report = getattr(sender, "send_report", None)
        if send_report is not None:
            from yuko.services.rich_docs import report_document

            return await send_report(chat_id, thread_id, body, report_document(report, short=short))
        return await sender.send_html(chat_id, thread_id, body)

    async def _undeliverable(self, task: WatchTask, report: ResearchReport, digest: str, error: str) -> str:
        await self._watches.add_run(
            task_id=task.id,
            status="undeliverable",
            result_summary=report.findings,
            result_hash=digest,
            error=error[:160],
        )
        language = detect_language(task.raw_request) or "uk"
        notice = catalog(language).WATCH_UNDELIVERABLE
        if self._sender is not None:
            if task.visibility == "private" and task.origin == "group":
                try:
                    await self._sender.send_html(task.origin_chat_id, 0, escape(notice))
                except Exception:
                    logger.info("Watch task %s could not note undeliverable delivery", task.id)
            elif task.chat_id != task.owner_user_id:
                try:
                    await self._sender.send_html(task.owner_user_id, 0, escape(notice))
                except Exception:
                    logger.info("Watch task %s owner notice was not delivered", task.id)
        return await self._record_failure(task, "undeliverable", error, undeliverable=True, already_recorded=True)

    async def _record_failure(
        self,
        task: WatchTask,
        status: str,
        error: str,
        *,
        undeliverable: bool,
        already_recorded: bool = False,
    ) -> str:
        if not already_recorded:
            await self._watches.add_run(task_id=task.id, status=status, error=error[:160])
        failures = task.failure_count + 1
        paused = failures >= FAILURE_LIMIT
        cadence = task.cadence or "weekly"
        nxt = None if paused else next_run_at(
            cadence,
            task.timezone or DEFAULT_TIMEZONE,
            task.local_hour or DEFAULT_HOUR,
            after=self._clock(),
        )
        await self._watches.save(
            replace(
                task,
                failure_count=failures,
                last_error=error[:160],
                last_run_at=self._clock(),
                next_run_at=nxt,
                locked_until=None,
                status="paused" if paused else task.status,
            )
        )
        if paused and self._ops is not None:
            await self._ops.publish(
                await self._ops.watch_paused(task_id=task.id, chat_id=task.chat_id, error_class=error[:80])
            )
        logger.info("Watch task %s recorded %s", task.id, status)
        return "paused" if paused else status

    async def _finish_success(self, task: WatchTask, digest: str, *, delivered: bool) -> None:
        cadence = task.cadence or "weekly"
        await self._watches.save(
            replace(
                task,
                last_result_hash=digest,
                last_run_at=self._clock(),
                failure_count=0,
                last_error=None,
                locked_until=None,
                next_run_at=next_run_at(
                    cadence,
                    task.timezone or DEFAULT_TIMEZONE,
                    task.local_hour or DEFAULT_HOUR,
                    after=self._clock(),
                ),
                status="active",
            )
        )
        _ = delivered

    async def _prefetch(self, task: WatchTask) -> str:
        query = task.query or task.subject or task.raw_request
        if task.subject_kind == "anime" and self._anime is not None:
            found = await self._anime.search(query)
            if found:
                return (
                    f"Title: {found.get('title')}\n"
                    f"Status: {found.get('status')}\n"
                    f"Score: {found.get('score')}\n"
                    f"Synopsis: {found.get('synopsis')}\n"
                    f"URL: {found.get('url')}"
                )
        if self._web is not None:
            return await self._web.context(query)
        return ""

    async def _candidates(self, query: str, kind: str) -> list[dict[str, str]]:
        found: list[dict[str, str]] = []
        if kind in {"anime", "custom"} and self._anime is not None and query.strip():
            shows: list[dict[str, Any]] = []
            search_many = getattr(self._anime, "search_many", None)
            if search_many is not None:
                try:
                    shows = list(await search_many(query, limit=5))
                except Exception:
                    shows = []
            if not shows:
                one = await self._anime.search(query)
                shows = [one] if one else []
            for show in shows:
                title = str(show.get("title") or "").strip()
                if title:
                    found.append({"title": title, "query": title, "kind": "anime"})
        if not found and self._web is not None and query.strip():
            try:
                results = await self._web.results(query, limit=5)
            except Exception:
                results = []
            for item in results:
                title = str(item.get("title") or "").strip()
                if title:
                    found.append({"title": title, "query": title, "kind": kind})
        # Keep distinct titles, preserving order.
        unique: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in found:
            key = item["title"].lower()
            if key in seen:
                continue
            seen.add(key)
            unique.append(item)
        return unique[:5]

    def _needs_choice(self, query: str, candidates: list[dict[str, str]], ambiguous: bool) -> bool:
        if ambiguous:
            return True
        if is_fuzzy(query):
            return True
        if len(candidates) > 1:
            needle = query.strip().lower()
            close = [
                item
                for item in candidates
                if needle and (needle in item["title"].lower() or item["title"].lower() in needle)
            ]
            if len(close) != 1:
                return True
        return False

    def _locked_subject(self, query: str, candidates: list[dict[str, str]]) -> str:
        needle = query.strip().lower()
        for item in candidates:
            title = item["title"]
            if title.strip().lower() == needle or needle in title.lower() or title.lower() in needle:
                if len(candidates) == 1 or title.strip().lower() == needle:
                    return title
        if len(candidates) == 1 and not is_fuzzy(query):
            title = candidates[0]["title"]
            if needle and (needle in title.lower() or title.lower() in needle):
                return title
        return query.strip()

    async def _clarification_prompt(
        self,
        task: WatchTask,
        language: str,
        chat_id: int,
        thread_id: int,
        candidates: list[dict[str, str]],
        *,
        reply_only: bool = False,
    ) -> WatchPrompt:
        strings = catalog(language)
        expires = self._clock() + ACTION_TTL
        rows: list[tuple[Button, ...]] = []
        button_ids: list[str] = []
        if not reply_only:
            for item in candidates[:5]:
                action = await self._pending.add(
                    kind="watch_candidate",
                    chat_id=chat_id,
                    owner_user_id=task.owner_user_id,
                    thread_id=thread_id,
                    expires_at=expires,
                    payload={
                        "task_id": task.id,
                        "subject": item["title"],
                        "query": item.get("query") or item["title"],
                        "language": language,
                    },
                )
                button_ids.append(action.id)
                rows.append((Button(item["title"][:40], callback_data(action.id, "pick")),))
            other = await self._pending.add(
                kind="watch_candidate",
                chat_id=chat_id,
                owner_user_id=task.owner_user_id,
                thread_id=thread_id,
                expires_at=expires,
                payload={"task_id": task.id, "language": language},
            )
            button_ids.append(other.id)
            rows.append((Button(strings.WATCH_OTHER, callback_data(other.id, "type")),))
        reply = await self._pending.add(
            kind="watch_candidate",
            chat_id=chat_id,
            owner_user_id=task.owner_user_id,
            thread_id=thread_id,
            expires_at=expires,
            payload={"task_id": task.id, "language": language, "reply": True},
        )
        text = strings.WATCH_CLARIFY if candidates else strings.WATCH_CLARIFY_EMPTY
        screen = Screen(text=text, rows=tuple(rows))
        force = Screen(
            text=strings.WATCH_TYPE_NAME,
            force_reply=True,
            force_reply_placeholder=strings.WATCH_NAME_PLACEHOLDER,
        )
        ids = tuple(button_ids) + (reply.id,)
        return WatchPrompt(
            screen=screen,
            force_reply=force,
            button_ids=tuple(button_ids),
            reply_id=reply.id,
            task_id=task.id,
            prompt_ids=ids,
        )

    async def _schedule_prompt(
        self,
        task: WatchTask,
        language: str,
        chat_id: int,
        thread_id: int,
        *,
        retry: bool = False,
    ) -> WatchPrompt:
        strings = catalog(language)
        expires = self._clock() + ACTION_TTL
        weekly = await self._pending.add(
            kind="watch_schedule",
            chat_id=chat_id,
            owner_user_id=task.owner_user_id,
            thread_id=thread_id,
            expires_at=expires,
            payload={"task_id": task.id, "language": language},
        )
        monthly = await self._pending.add(
            kind="watch_schedule",
            chat_id=chat_id,
            owner_user_id=task.owner_user_id,
            thread_id=thread_id,
            expires_at=expires,
            payload={"task_id": task.id, "language": language},
        )
        reply = await self._pending.add(
            kind="watch_schedule",
            chat_id=chat_id,
            owner_user_id=task.owner_user_id,
            thread_id=thread_id,
            expires_at=expires,
            payload={"task_id": task.id, "language": language, "reply": True},
        )
        subject = escape(task.subject or task.query or "")
        text = strings.WATCH_CADENCE_RETRY if retry else strings.WATCH_CADENCE.format(subject=subject)
        screen = Screen(
            text=text,
            rows=(
                (
                    Button(strings.WATCH_WEEKLY, callback_data(weekly.id, "week")),
                    Button(strings.WATCH_MONTHLY, callback_data(monthly.id, "month")),
                ),
            ),
        )
        force = Screen(
            text=strings.WATCH_TYPE_CADENCE,
            force_reply=True,
            force_reply_placeholder=strings.WATCH_CADENCE_PLACEHOLDER,
        )
        ids = (weekly.id, monthly.id, reply.id)
        return WatchPrompt(
            screen=screen,
            force_reply=force,
            button_ids=(weekly.id, monthly.id),
            reply_id=reply.id,
            task_id=task.id,
            prompt_ids=ids,
        )

    async def _confirm_prompt(
        self,
        task: WatchTask,
        language: str,
        chat_id: int,
        thread_id: int,
    ) -> WatchPrompt:
        strings = catalog(language)
        expires = self._clock() + ACTION_TTL
        yes = await self._pending.add(
            kind="watch_confirm",
            chat_id=chat_id,
            owner_user_id=task.owner_user_id,
            thread_id=thread_id,
            expires_at=expires,
            payload={"task_id": task.id, "language": language},
        )
        no = await self._pending.add(
            kind="watch_confirm",
            chat_id=chat_id,
            owner_user_id=task.owner_user_id,
            thread_id=thread_id,
            expires_at=expires,
            payload={"task_id": task.id, "language": language},
        )
        text = strings.WATCH_CONFIRM.format(
            subject=escape(task.subject or ""),
            cadence=escape(self._cadence_label(task.cadence, language)),
            place=escape(delivery_place(task, language)),
            timezone=escape(task.timezone or DEFAULT_TIMEZONE),
            hour=f"{task.local_hour:02d}:00",
        )
        screen = Screen(
            text=text,
            rows=(
                (
                    Button(strings.WATCH_CONFIRM_YES, callback_data(yes.id, "yes"), style="success"),
                    Button(strings.WATCH_CONFIRM_NO, callback_data(no.id, "no"), style="danger"),
                ),
            ),
        )
        return WatchPrompt(
            screen=screen,
            button_ids=(yes.id, no.id),
            task_id=task.id,
            prompt_ids=(yes.id, no.id),
        )

    async def _store_cadence(self, task: WatchTask, cadence: str) -> WatchTask:
        updated = replace(task, cadence=cadence, status="awaiting_confirm")
        return await self._watches.save(updated)

    async def _activate(self, task: WatchTask) -> WatchTask:
        cadence = task.cadence if task.cadence in {"weekly", "monthly"} else "weekly"
        updated = replace(
            task,
            cadence=cadence,
            status="active",
            timezone=task.timezone or DEFAULT_TIMEZONE,
            local_hour=task.local_hour or DEFAULT_HOUR,
            next_run_at=next_run_at(
                cadence,
                task.timezone or DEFAULT_TIMEZONE,
                task.local_hour or DEFAULT_HOUR,
                after=self._clock(),
                first=True,
            ),
            locked_until=None,
            failure_count=0,
            last_error=None,
        )
        return await self._watches.save(updated)

    async def _task_button(
        self,
        kind: str,
        user_id: int,
        chat_id: int,
        thread_id: int,
        task_id: int,
        language: str,
        verb: str,
    ) -> str:
        action = await self._pending.add(
            kind=kind,
            chat_id=chat_id,
            owner_user_id=user_id,
            thread_id=thread_id,
            expires_at=self._clock() + ACTION_TTL,
            payload={"task_id": task_id, "language": language, "verb": verb},
        )
        return action.id

    async def _task_action(
        self,
        kind: str,
        verb: str,
        payload: dict[str, Any],
        actor_id: int,
        language: str,
        chat_id: int,
        thread_id: int,
    ) -> CallbackOutcome:
        strings = catalog(language)
        task = await self._watches.get(int(payload.get("task_id") or 0))
        if task is None or task.owner_user_id != actor_id:
            return CallbackOutcome(toast=strings.WATCH_MISSING, alert=True)
        if kind == "task_pause" and verb == "pause":
            if task.status != "active":
                return CallbackOutcome(toast=strings.TASKS_NOT_ACTIVE, alert=True)
            await self._watches.save(replace(task, status="paused", locked_until=None))
            screen = await self.tasks_screen(
                user_id=actor_id, chat_id=chat_id, thread_id=thread_id, language=language
            )
            return CallbackOutcome(edit=screen, changed=True, toast=strings.TASKS_PAUSED)
        if kind == "task_resume" and verb == "resume":
            if task.status not in {"paused", "failed"}:
                return CallbackOutcome(toast=strings.TASKS_NOT_PAUSED, alert=True)
            nxt = task.next_run_at
            if nxt is None or nxt <= self._clock():
                nxt = next_run_at(
                    task.cadence or "weekly",
                    task.timezone or DEFAULT_TIMEZONE,
                    task.local_hour or DEFAULT_HOUR,
                    after=self._clock(),
                    first=True,
                )
            await self._watches.save(
                replace(task, status="active", next_run_at=nxt, locked_until=None, failure_count=0)
            )
            screen = await self.tasks_screen(
                user_id=actor_id, chat_id=chat_id, thread_id=thread_id, language=language
            )
            return CallbackOutcome(edit=screen, changed=True, toast=strings.TASKS_RESUMED)
        if kind == "task_cancel" and verb == "ask":
            expires = self._clock() + ACTION_TTL
            yes = await self._pending.add(
                kind="task_cancel",
                chat_id=chat_id,
                owner_user_id=actor_id,
                thread_id=thread_id,
                expires_at=expires,
                payload={"task_id": task.id, "language": language},
            )
            no = await self._pending.add(
                kind="task_cancel",
                chat_id=chat_id,
                owner_user_id=actor_id,
                thread_id=thread_id,
                expires_at=expires,
                payload={"task_id": task.id, "language": language},
            )
            screen = Screen(
                text=strings.TASKS_CANCEL_ASK.format(subject=escape(task.subject or task.raw_request)),
                rows=(
                    (
                        Button(strings.TASKS_CANCEL_YES, callback_data(yes.id, "drop"), style="danger"),
                        Button(strings.TASKS_CANCEL_NO, callback_data(no.id, "keep")),
                    ),
                ),
            )
            return CallbackOutcome(edit=screen, changed=True)
        if kind == "task_cancel" and verb == "drop":
            await self._watches.save(replace(task, status="cancelled", next_run_at=None, locked_until=None))
            screen = await self.tasks_screen(
                user_id=actor_id, chat_id=chat_id, thread_id=thread_id, language=language
            )
            return CallbackOutcome(edit=screen, changed=True, toast=strings.TASKS_CANCELLED)
        if kind == "task_cancel" and verb == "keep":
            screen = await self.tasks_screen(
                user_id=actor_id, chat_id=chat_id, thread_id=thread_id, language=language
            )
            return CallbackOutcome(edit=screen, changed=True)
        return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)

    def _with_group_privacy(self, task: WatchTask, prompt: WatchPrompt, language: str) -> WatchPrompt:
        if task.origin == "group" and task.visibility == "private":
            return replace(
                prompt,
                private_in_group=True,
                group_notice=prompt.group_notice or self.group_setup_notice(language, task.id),
            )
        return prompt

    async def _close_clarification_actions(self, user_id: int, task_id: int) -> None:
        """Consume leftover name buttons and the exact-name reply after the subject is locked."""
        for action in await self._pending.list_open_for_owner(user_id, kind="watch_candidate"):
            if int(action.payload.get("task_id") or 0) != task_id:
                continue
            await self._pending.consume(action.id)

    def _callback_prompt(self, prompt: WatchPrompt, edit: Screen | None = None) -> CallbackOutcome:
        return CallbackOutcome(
            edit=edit or prompt.screen,
            changed=True,
            prompt=prompt.force_reply,
            prompt_ids=prompt.button_ids,
            reply_prompt_id=prompt.reply_id,
        )

    def _prompt_result(
        self,
        request: TurnRequest,
        language: str,
        prompt: WatchPrompt,
        task: WatchTask | None = None,
    ) -> TurnResult:
        if task is not None:
            prompt = self._with_group_privacy(task, prompt, language)
        return TurnResult(
            kind="watch",
            chat_id=request.chat_id,
            thread_id=request.thread_id,
            user_id=request.user_id,
            language=language,
            steps=("pending", "watch"),
            chat_type=request.chat_type,
            watch_prompt=prompt,
            screen=prompt.screen,
        )

    def _text_result(self, request: TurnRequest, language: str, text: str) -> TurnResult:
        from yuko.domain.turn import OutgoingMessage

        return TurnResult(
            kind="watch",
            messages=(OutgoingMessage(text=text, html=True),),
            chat_id=request.chat_id,
            thread_id=request.thread_id,
            user_id=request.user_id,
            language=language,
            steps=("pending",),
            chat_type=request.chat_type,
        )

    def _cadence_label(self, cadence: str | None, language: str) -> str:
        strings = catalog(language)
        if cadence == "monthly":
            return strings.WATCH_MONTHLY
        if cadence == "weekly":
            return strings.WATCH_WEEKLY
        return cadence or "—"

    def _status_label(self, status: str, language: str) -> str:
        strings = catalog(language)
        labels = {
            "draft": strings.TASKS_STATUS_DRAFT,
            "awaiting_clarification": strings.TASKS_STATUS_CLARIFY,
            "awaiting_schedule": strings.TASKS_STATUS_SCHEDULE,
            "awaiting_confirm": strings.TASKS_STATUS_CONFIRM,
            "active": strings.TASKS_STATUS_ACTIVE,
            "paused": strings.TASKS_STATUS_PAUSED,
            "cancelled": strings.TASKS_STATUS_CANCELLED,
            "failed": strings.TASKS_STATUS_FAILED,
        }
        return labels.get(status, status)
