"""Create, list, and update chat work items. Handlers render the returned screen."""

from __future__ import annotations

import html
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from yuko.domain.turn import Mention
from yuko.domain.view import Button, CallbackOutcome, Screen
from yuko.domain.work import (
    CLOSED_STATUSES,
    GROUP_TYPES,
    OPEN_STATUSES,
    DueMoment,
    WorkAsk,
    WorkItem,
    can_edit,
    can_view,
    clip_note,
    clip_title,
    default_visibility,
    dependency_cycle,
    due_is_overdue,
    format_due_stamp,
    parse_due_text,
    parse_todo_command,
    parse_work_phrase,
    parse_work_plan,
    parse_work_progress_update,
    names_match,
    step_title,
)
from yuko.i18n import catalog
from yuko.repositories.chats import ChatRepository
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.repositories.users import UserRepository
from yuko.repositories.work_items import WorkItemRepository
from yuko.services.memory import callback_data

CLOSED_LIST_LIMIT = 10
OPEN_BUTTON_LIMIT = 50
ACTION_TTL = timedelta(days=1)
TODO_TAKE_KIND = "todo_take"
TODO_DONE_KIND = "todo_done"


def escape(value: str) -> str:
    return html.escape(value or "", quote=False)


@dataclass(frozen=True, slots=True)
class WorkContext:
    user_id: int
    chat_id: int
    thread_id: int
    chat_type: str
    language: str
    reply_to_user_id: int | None = None
    mentions: tuple[Mention, ...] = ()
    bot_id: int = 0
    public_view: bool = False


class WorkService:
    def __init__(
        self,
        items: WorkItemRepository,
        users: UserRepository,
        chats: ChatRepository,
        clock: Callable[[], datetime] | None = None,
        pending: PendingActionRepository | None = None,
    ) -> None:
        self._items = items
        self._users = users
        self._chats = chats
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._pending = pending

    async def handle_command(self, raw_args: str | None, context: WorkContext) -> Screen:
        return await self.apply(parse_todo_command(raw_args), context)

    async def handle_phrase(self, text: str, context: WorkContext) -> Screen | None:
        ask = parse_work_phrase(text)
        if ask is not None:
            return await self.apply(ask, context)
        plan = parse_work_plan(text)
        if plan is not None:
            return await self._apply_plan(plan, context)
        update = parse_work_progress_update(text)
        if update is None:
            return None
        return await self._apply_progress_update(update, context)

    async def apply(self, ask: WorkAsk, context: WorkContext) -> Screen:
        strings = catalog(context.language)
        if ask.action == "usage":
            return Screen(text=strings.TODO_USAGE)
        if ask.action == "list":
            return await self.list_screen(context, closed=False)
        if ask.action == "list_done":
            return await self.list_screen(context, closed=True)
        if ask.action == "create":
            return await self._create(ask, context)
        if ask.item_id is None:
            return Screen(text=strings.TODO_USAGE)
        item = await self._visible_item(ask.item_id, context)
        if item is None:
            return Screen(text=strings.TODO_MISSING)
        if ask.action == "show":
            return Screen(text=await self._detail(item, context))
        if not can_edit(item, context.user_id):
            return Screen(text=strings.TODO_FORBIDDEN)
        if ask.action == "status":
            return await self._set_status(item, ask.status or "open", context)
        if ask.action == "progress":
            return await self._set_progress(item, ask.note or "", context)
        if ask.action == "block":
            return await self._block(item, ask.note or "", context)
        if ask.action == "unblock":
            return await self._unblock(item, context)
        if ask.action == "assign":
            return await self._assign(item, ask.assignee_token, context)
        if ask.action == "depend":
            return await self._depend(item, ask, context)
        if ask.action == "due":
            return await self._due(item, ask, context)
        if ask.action == "close":
            return await self._close(item, context, status="done")
        if ask.action == "cancel":
            return await self._close(item, context, status="cancelled")
        return Screen(text=strings.TODO_USAGE)

    async def list_screen(self, context: WorkContext, *, closed: bool) -> Screen:
        strings = catalog(context.language)
        visible = [
            item
            for item in await self._items.list_in_thread(context.chat_id, context.thread_id)
            if can_view(item, context.user_id)
        ]
        if closed:
            chosen = [item for item in visible if item.status in CLOSED_STATUSES][-CLOSED_LIST_LIMIT:]
            title = strings.TODO_CLOSED_TITLE
            empty = strings.TODO_CLOSED_EMPTY
        else:
            chosen = [item for item in visible if item.status in OPEN_STATUSES]
            title = strings.TODO_TITLE_GROUP if context.chat_type in GROUP_TYPES else strings.TODO_TITLE_PRIVATE
            empty = strings.TODO_EMPTY
        if not chosen:
            return Screen(text=f"<b>{title}</b>\n\n{empty}")
        lines = [f"<b>{title}</b>", ""]
        rows: list[tuple[Button, ...]] = []
        for item in chosen:
            lines.append(await self._line(item, context))
            if not closed and len(rows) < OPEN_BUTTON_LIMIT:
                row = await self._list_buttons(item, context)
                if row:
                    rows.append(row)
        return Screen(text="\n".join(lines), rows=tuple(rows))

    async def _apply_plan(self, plan, context: WorkContext) -> Screen:
        previous_stage_ids: list[int] = []
        current_stage: int | None = None
        stage_ids: list[int] = []
        for planned in plan.items:
            if current_stage is None:
                current_stage = planned.stage
            elif planned.stage != current_stage:
                previous_stage_ids = stage_ids
                stage_ids = []
                current_stage = planned.stage
            depends_on_id = previous_stage_ids[0] if len(previous_stage_ids) == 1 else None
            tokens = planned.assignee_tokens or tuple("" for _ in range(planned.copies))
            title = planned.title
            if planned.step_key:
                title = step_title(planned.step_key, context.language)
            for token in tokens:
                assignee_id = await self._resolve_spoken_member(token, context) if token else None
                status = planned.status if planned.status in {"open", "doing", "done"} else "open"
                created = await self._items.create(
                    chat_id=context.chat_id,
                    thread_id=context.thread_id,
                    created_by=context.user_id,
                    visibility=default_visibility(context.chat_type),
                    title=title,
                    status="doing" if status == "doing" else "open",
                    assignee_user_id=assignee_id,
                    progress_note=planned.progress_note,
                    depends_on_id=depends_on_id,
                )
                if status == "done":
                    created = await self._items.save(
                        replace(created, status="done", closed_at=self._clock())
                    )
                elif planned.progress_note and created.status == "open":
                    created = await self._items.save(replace(created, status="doing"))
                stage_ids.append(created.id)
        return await self.list_screen(context, closed=False)

    async def _apply_progress_update(self, update, context: WorkContext) -> Screen | None:
        matched = await self._matching_open_items(update, context)
        if not matched:
            return None
        if update.step_key and not update.assignee_tokens and len(matched) != 1:
            return await self.list_screen(context, closed=False)
        editable = [item for item in matched if can_edit(item, context.user_id)]
        if not editable:
            return Screen(text=catalog(context.language).TODO_FORBIDDEN)
        now = self._clock()
        for item in editable:
            if update.status == "done":
                await self._items.save(replace(item, status="done", closed_at=now))
                continue
            status = update.status or item.status
            if status == "open":
                status = "doing"
            await self._items.save(
                replace(
                    item,
                    status=status,
                    progress_note=update.progress_note or item.progress_note,
                    closed_at=None,
                )
            )
        return await self.list_screen(context, closed=False)

    async def _matching_open_items(self, update, context: WorkContext) -> list:
        visible = [
            item
            for item in await self._items.list_in_thread(context.chat_id, context.thread_id)
            if can_view(item, context.user_id) and item.status in OPEN_STATUSES
        ]
        assignee_ids: set[int] = set()
        for token in update.assignee_tokens:
            resolved = await self._resolve_spoken_member(token, context)
            if resolved is not None:
                assignee_ids.add(resolved)
        matched = []
        for item in visible:
            if update.step_key and not self._item_matches_step(item, update.step_key, context.language):
                continue
            if assignee_ids and item.assignee_user_id not in assignee_ids:
                continue
            if update.assignee_tokens and not assignee_ids:
                continue
            matched.append(item)
        if update.only_one_open and len(matched) != 1:
            return []
        return matched

    def _item_matches_step(self, item, step_key: str, language: str) -> bool:
        title = (item.title or "").casefold()
        labels = {step_title(step_key, "uk").casefold(), step_title(step_key, "en").casefold()}
        if title in labels or any(label in title for label in labels):
            return True
        return step_key in title

    async def _create(self, ask: WorkAsk, context: WorkContext) -> Screen:
        strings = catalog(context.language)
        title = clip_title(ask.title or "")
        if not title:
            return Screen(text=strings.TODO_NEED_TITLE)
        item = await self._items.create(
            chat_id=context.chat_id,
            thread_id=context.thread_id,
            created_by=context.user_id,
            visibility=default_visibility(context.chat_type),
            title=title,
            status="open",
            assignee_user_id=context.user_id,
        )
        return Screen(text=strings.TODO_CREATED.format(detail=await self._detail(item, context)))

    async def _set_status(self, item: WorkItem, status: str, context: WorkContext) -> Screen:
        strings = catalog(context.language)
        if status not in {"open", "doing"}:
            return Screen(text=strings.TODO_USAGE)
        blocker = None if status != "blocked" else item.blocker_note
        updated = await self._items.save(
            replace(item, status=status, blocker_note=blocker, closed_at=None)
        )
        return Screen(text=await self._detail(updated, context))

    async def _set_progress(self, item: WorkItem, note: str, context: WorkContext) -> Screen:
        strings = catalog(context.language)
        cleaned = clip_note(note)
        if not cleaned:
            return Screen(text=strings.TODO_USAGE)
        status = item.status if item.status in OPEN_STATUSES else "doing"
        if status == "open":
            status = "doing"
        updated = await self._items.save(replace(item, progress_note=cleaned, status=status, closed_at=None))
        return Screen(text=await self._detail(updated, context))

    async def _block(self, item: WorkItem, note: str, context: WorkContext) -> Screen:
        strings = catalog(context.language)
        cleaned = clip_note(note)
        if not cleaned:
            return Screen(text=strings.TODO_NEED_BLOCKER)
        updated = await self._items.save(
            replace(item, status="blocked", blocker_note=cleaned, closed_at=None)
        )
        return Screen(text=strings.TODO_BLOCKED.format(detail=await self._detail(updated, context)))

    async def _unblock(self, item: WorkItem, context: WorkContext) -> Screen:
        updated = await self._items.save(
            replace(item, status="doing", blocker_note=None, closed_at=None)
        )
        return Screen(text=await self._detail(updated, context))

    async def _assign(self, item: WorkItem, token: str | None, context: WorkContext) -> Screen:
        strings = catalog(context.language)
        assignee_id = await self._resolve_assignee(token, context)
        if assignee_id is None:
            return Screen(text=strings.TODO_ASSIGNEE_UNKNOWN)
        if not await self._assignee_in_chat(assignee_id, context):
            return Screen(text=strings.TODO_ASSIGNEE_UNKNOWN)
        status = "doing" if item.status == "open" else item.status
        updated = await self._items.save(replace(item, assignee_user_id=assignee_id, status=status))
        name = await self._person_label(assignee_id, context)
        return Screen(
            text=strings.TODO_ASSIGNED.format(
                id=updated.id,
                name=escape(name),
                detail=await self._detail(updated, context),
            )
        )

    async def _depend(self, item: WorkItem, ask: WorkAsk, context: WorkContext) -> Screen:
        strings = catalog(context.language)
        if ask.clear_dependency:
            updated = await self._items.save(replace(item, depends_on_id=None))
            return Screen(text=await self._detail(updated, context))
        if ask.depends_on_id is None:
            return Screen(text=strings.TODO_USAGE)
        other = await self._visible_item(ask.depends_on_id, context)
        if other is None:
            return Screen(text=strings.TODO_DEPEND_MISSING)
        edges = {
            row.id: row.depends_on_id
            for row in await self._items.list_in_thread(context.chat_id, context.thread_id)
        }
        if dependency_cycle(item.id, other.id, edges):
            return Screen(text=strings.TODO_CYCLE)
        updated = await self._items.save(replace(item, depends_on_id=other.id))
        return Screen(
            text=strings.TODO_DEPENDS.format(
                id=updated.id,
                other=other.id,
                title=escape(other.title),
            )
        )

    async def _due(self, item: WorkItem, ask: WorkAsk, context: WorkContext) -> Screen:
        strings = catalog(context.language)
        now = self._clock()
        if ask.clear_due:
            updated = await self._items.save(
                replace(item, due_at=None, due_has_time=False, due_reminded_at=None)
            )
            return Screen(text=await self._detail(updated, context))
        parsed = parse_due_text(ask.due_text, now)
        if parsed == "clear":
            updated = await self._items.save(
                replace(item, due_at=None, due_has_time=False, due_reminded_at=None)
            )
            return Screen(text=await self._detail(updated, context))
        if not isinstance(parsed, DueMoment):
            return Screen(text=strings.TODO_DUE_HINT)
        updated = await self._items.save(
            replace(
                item,
                due_at=parsed.at,
                due_has_time=parsed.has_time,
                due_reminded_at=None,
            )
        )
        return Screen(text=await self._detail(updated, context))

    async def _close(self, item: WorkItem, context: WorkContext, *, status: str) -> Screen:
        strings = catalog(context.language)
        now = datetime.now(timezone.utc)
        updated = await self._items.save(replace(item, status=status, closed_at=now))
        detail = await self._detail(updated, context)
        waiting = await self._waiting_on(item, context)
        key = strings.TODO_CLOSED if status == "done" else strings.TODO_CANCELLED
        text = key.format(detail=detail)
        if waiting:
            names = ", ".join(f"#{row.id}" for row in waiting)
            text = f"{text}\n{strings.TODO_STILL_WAITING.format(items=names)}"
        return Screen(text=text)

    async def handle_callback(
        self,
        *,
        kind: str,
        verb: str,
        payload: dict,
        actor_id: int,
        language: str,
        chat_id: int,
        thread_id: int,
        action_id: str,
    ) -> CallbackOutcome:
        strings = catalog(language)
        if self._pending is None:
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        expected = {"take": TODO_TAKE_KIND, "done": TODO_DONE_KIND}.get(verb)
        if expected is None or kind != expected:
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        try:
            item_id = int(payload.get("item_id") or 0)
        except (TypeError, ValueError):
            item_id = 0
        context = WorkContext(
            user_id=actor_id,
            chat_id=chat_id,
            thread_id=thread_id,
            chat_type="private" if chat_id > 0 else "supergroup",
            language=language,
            public_view=chat_id < 0,
        )
        item = await self._visible_item(item_id, context) if item_id else None
        if item is None:
            return CallbackOutcome(toast=strings.TODO_MISSING, alert=True)
        if item.status not in OPEN_STATUSES:
            await self._pending.consume(action_id)
            listed = await self.list_screen(context, closed=False)
            return CallbackOutcome(
                edit=listed,
                changed=True,
                toast=strings.TODO_ALREADY_CLOSED,
                alert=True,
            )
        if verb == "done" and not can_edit(item, actor_id):
            return CallbackOutcome(toast=strings.TODO_FORBIDDEN, alert=True)
        if verb == "take" and not await self._tapper_can_take(actor_id, context):
            return CallbackOutcome(toast=strings.TODO_ASSIGNEE_UNKNOWN, alert=True)
        consumed = await self._pending.consume(action_id)
        if consumed is None:
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        fresh = await self._visible_item(item_id, context)
        if fresh is None:
            return CallbackOutcome(toast=strings.TODO_MISSING, alert=True)
        if fresh.status not in OPEN_STATUSES:
            listed = await self.list_screen(context, closed=False)
            return CallbackOutcome(
                edit=listed,
                changed=True,
                toast=strings.TODO_ALREADY_CLOSED,
                alert=True,
            )
        if verb == "done" and not can_edit(fresh, actor_id):
            return CallbackOutcome(toast=strings.TODO_FORBIDDEN, alert=True)
        if verb == "take":
            return await self._take_from_button(fresh, context)
        return await self._done_from_button(fresh, context)

    async def _take_from_button(self, item: WorkItem, context: WorkContext) -> CallbackOutcome:
        strings = catalog(context.language)
        if item.assignee_user_id == context.user_id and item.status == "doing":
            listed = await self.list_screen(context, closed=False)
            return CallbackOutcome(edit=listed, changed=True, toast=strings.TODO_ALREADY_YOURS)
        updated = await self._items.take_if_open(item.id, context.user_id)
        if updated is None:
            listed = await self.list_screen(context, closed=False)
            return CallbackOutcome(
                edit=listed,
                changed=True,
                toast=strings.TODO_ALREADY_CLOSED,
                alert=True,
            )
        listed = await self.list_screen(context, closed=False)
        name = await self._person_label(updated.assignee_user_id, context)
        notice = strings.TODO_TAKEN.format(id=updated.id, name=escape(name))
        return CallbackOutcome(
            edit=Screen(text=f"{notice}\n\n{listed.text}", rows=listed.rows, html=listed.html),
            changed=True,
            toast=strings.TODO_TAKEN_TOAST,
        )

    async def _done_from_button(self, item: WorkItem, context: WorkContext) -> CallbackOutcome:
        strings = catalog(context.language)
        waiting = await self._waiting_on(item, context)
        updated = await self._items.close_if_open(item.id, datetime.now(timezone.utc))
        if updated is None:
            listed = await self.list_screen(context, closed=False)
            return CallbackOutcome(
                edit=listed,
                changed=True,
                toast=strings.TODO_ALREADY_CLOSED,
                alert=True,
            )
        listed = await self.list_screen(context, closed=False)
        text = f"{strings.TODO_DONE_NOTICE.format(id=item.id)}\n\n{listed.text}"
        if waiting:
            names = ", ".join(f"#{row.id}" for row in waiting)
            text = f"{text}\n{strings.TODO_STILL_WAITING.format(items=names)}"
        return CallbackOutcome(
            edit=Screen(text=text, rows=listed.rows, html=listed.html),
            changed=True,
            toast=strings.TODO_DONE_TOAST,
        )

    async def _list_buttons(
        self, item: WorkItem, context: WorkContext
    ) -> tuple[Button, ...] | None:
        if self._pending is None:
            return None
        strings = catalog(context.language)
        expires = self._clock() + ACTION_TTL
        take = await self._pending.add(
            kind=TODO_TAKE_KIND,
            chat_id=context.chat_id,
            thread_id=context.thread_id,
            expires_at=expires,
            payload={"item_id": item.id, "language": context.language},
        )
        done = await self._pending.add(
            kind=TODO_DONE_KIND,
            chat_id=context.chat_id,
            thread_id=context.thread_id,
            expires_at=expires,
            payload={"item_id": item.id, "language": context.language},
        )
        return (
            Button(strings.TODO_TAKE_N.format(n=item.id), callback_data(take.id, "take")),
            Button(strings.TODO_DONE_N.format(n=item.id), callback_data(done.id, "done")),
        )

    async def _waiting_on(self, item: WorkItem, context: WorkContext) -> list[WorkItem]:
        return [
            row
            for row in await self._items.dependents_of(item.id)
            if row.chat_id == context.chat_id
            and row.thread_id == context.thread_id
            and row.status in OPEN_STATUSES
            and can_view(row, context.user_id)
        ]

    async def _visible_item(self, item_id: int, context: WorkContext) -> WorkItem | None:
        item = await self._items.get(item_id)
        if item is None:
            return None
        if item.chat_id != context.chat_id or item.thread_id != context.thread_id:
            return None
        if not can_view(item, context.user_id):
            return None
        return item

    async def _line(self, item: WorkItem, context: WorkContext) -> str:
        strings = catalog(context.language)
        bits = [
            f"#{item.id} {escape(item.title)}",
            escape(self._status_label(item.status, context.language)),
            escape(await self._person_label(item.assignee_user_id, context)),
        ]
        if item.depends_on_id:
            bits.append(strings.TODO_WAITS.format(id=item.depends_on_id))
        due_bit = self._due_bit(item, context)
        if due_bit:
            bits.append(due_bit)
        if item.status == "blocked" and item.blocker_note:
            bits.append(escape(item.blocker_note))
        elif item.progress_note:
            bits.append(escape(item.progress_note))
        return " · ".join(bits)

    async def _detail(self, item: WorkItem, context: WorkContext) -> str:
        strings = catalog(context.language)
        lines = [
            strings.TODO_DETAIL.format(
                id=item.id,
                title=escape(item.title),
                status=escape(self._status_label(item.status, context.language)),
                name=escape(await self._person_label(item.assignee_user_id, context)),
            )
        ]
        if item.progress_note:
            lines.append(strings.TODO_PROGRESS.format(note=escape(item.progress_note)))
        if item.blocker_note:
            lines.append(strings.TODO_BLOCKER.format(note=escape(item.blocker_note)))
        if item.depends_on_id:
            other = await self._items.get(item.depends_on_id)
            title = escape(other.title) if other and can_view(other, context.user_id) else ""
            if title:
                lines.append(strings.TODO_DEPENDS_LINE.format(id=item.depends_on_id, title=title))
            else:
                lines.append(strings.TODO_WAITS.format(id=item.depends_on_id))
        due_line = self._due_line(item, context)
        if due_line:
            lines.append(due_line)
        return "\n".join(lines)

    def _due_bit(self, item: WorkItem, context: WorkContext) -> str | None:
        stamp = format_due_stamp(item, now=self._clock())
        if stamp is None:
            return None
        strings = catalog(context.language)
        label = strings.TODO_DUE.format(when=stamp)
        if due_is_overdue(item, self._clock()):
            return f"{label} · {strings.TODO_OVERDUE}"
        return label

    def _due_line(self, item: WorkItem, context: WorkContext) -> str | None:
        stamp = format_due_stamp(item, now=self._clock())
        if stamp is None:
            return None
        strings = catalog(context.language)
        line = strings.TODO_DUE_LINE.format(when=stamp)
        if due_is_overdue(item, self._clock()):
            return f"{line} {strings.TODO_OVERDUE}."
        return line

    def _status_label(self, status: str, language: str) -> str:
        strings = catalog(language)
        return {
            "open": strings.TODO_STATUS_OPEN,
            "doing": strings.TODO_STATUS_DOING,
            "blocked": strings.TODO_STATUS_BLOCKED,
            "done": strings.TODO_STATUS_DONE,
            "cancelled": strings.TODO_STATUS_CANCELLED,
        }.get(status, status)

    async def _person_label(self, user_id: int | None, context: WorkContext) -> str:
        strings = catalog(context.language)
        if user_id is None:
            return strings.TODO_UNASSIGNED
        if user_id == context.user_id and not self._public_names(context):
            return strings.TODO_YOU
        user = await self._users.get(user_id)
        if user and user.first_name:
            return user.first_name
        if user and user.username:
            return f"@{user.username}"
        return strings.TODO_SOMEONE

    async def _resolve_spoken_member(self, token: str | None, context: WorkContext) -> int | None:
        """Resolve a spoken plan name in this chat. Do not fall back to a reply target."""
        raw = (token or "").strip()
        if not raw:
            return None
        handle = raw.lstrip("@").strip()
        if raw.startswith("@"):
            return await self._resolve_explicit_handle(raw, context)
        matches = await self._first_name_matches(handle, context)
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            return None
        return await self._resolve_explicit_handle(handle, context)

    async def _resolve_explicit_handle(self, token: str, context: WorkContext) -> int | None:
        mention_id = self._mention_id(token, context)
        if mention_id is not None and await self._assignee_in_chat(mention_id, context):
            return mention_id
        handle = token.lstrip("@").strip()
        found = await self._users.find_by_username(handle)
        if found is not None and await self._assignee_in_chat(found.user_id, context):
            return found.user_id
        return None

    async def _resolve_assignee(self, token: str | None, context: WorkContext) -> int | None:
        if context.reply_to_user_id and context.reply_to_user_id != context.bot_id and not (token or "").strip():
            return context.reply_to_user_id
        raw = (token or "").strip()
        if not raw and context.reply_to_user_id and context.reply_to_user_id != context.bot_id:
            return context.reply_to_user_id
        if raw.casefold() in {"me", "мене", "я", "собі"}:
            return context.user_id
        mention_id = self._mention_id(raw, context)
        if mention_id is not None:
            return mention_id
        handle = raw.lstrip("@").strip()
        if handle:
            found = await self._users.find_by_username(handle)
            if found is not None:
                return found.user_id
            named = await self._find_by_first_name(handle, context)
            if named is not None:
                return named
        if context.reply_to_user_id and context.reply_to_user_id != context.bot_id:
            return context.reply_to_user_id
        return None

    def _mention_id(self, token: str, context: WorkContext) -> int | None:
        needle = token.lstrip("@").casefold()
        for mention in context.mentions:
            if mention.user_id and (
                not needle
                or (mention.username and mention.username.casefold() == needle)
                or token == ""
            ):
                if mention.user_id != context.bot_id:
                    return mention.user_id
        if not token:
            for mention in context.mentions:
                if mention.user_id and mention.user_id != context.bot_id:
                    return mention.user_id
        return None

    def _public_names(self, context: WorkContext) -> bool:
        return context.public_view or context.chat_type in GROUP_TYPES

    async def _find_by_first_name(self, name: str, context: WorkContext) -> int | None:
        matches = await self._first_name_matches(name, context)
        if len(matches) == 1:
            return matches[0]
        return None

    async def _first_name_matches(self, name: str, context: WorkContext) -> list[int]:
        matches: list[int] = []
        for user_id in await self._chats.list_member_ids(context.chat_id):
            user = await self._users.get(user_id)
            if user and user.first_name and names_match(user.first_name, name):
                matches.append(user_id)
        return matches

    async def _assignee_in_chat(self, user_id: int, context: WorkContext) -> bool:
        if context.chat_type == "private":
            return user_id == context.chat_id or user_id == context.user_id
        return await self._chats.get_member(context.chat_id, user_id) is not None

    async def _tapper_can_take(self, user_id: int, context: WorkContext) -> bool:
        """A tap in this chat is enough. Membership is otherwise stored only after a message."""
        if context.chat_type == "private":
            return await self._assignee_in_chat(user_id, context)
        await self._chats.touch_member(context.chat_id, user_id)
        return True
