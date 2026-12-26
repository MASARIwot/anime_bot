"""Chat work-list shapes and deterministic ask parsing. No I/O."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from yuko.domain.addressing import YUKO

STATUSES = ("open", "doing", "blocked", "done", "cancelled")
OPEN_STATUSES = frozenset({"open", "doing", "blocked"})
CLOSED_STATUSES = frozenset({"done", "cancelled"})
VISIBILITIES = ("private", "chat")
GROUP_TYPES = frozenset({"group", "supergroup"})

TITLE_MAX = 200
NOTE_MAX = 280
DUE_ZONE = ZoneInfo("Europe/Kyiv")
DUE_REMINDER_CLOCK = time(9, 0)

_ITEM = r"#?(\d+)"
_SPACE = re.compile(r"\s+")
_APOSTROPHE = re.compile(r"[ʼ'’`ʹ]")
_CLEAR_DUE = frozenset(
    {
        "none",
        "clear",
        "off",
        "no",
        "немає",
        "нема",
        "без дати",
        "без терміну",
        "зняти",
    }
)
_TODAY = frozenset({"сьогодні", "today"})
_TOMORROW = frozenset({"завтра", "tomorrow"})
_WEEKDAYS = {
    "понеділок": 0,
    "понеділка": 0,
    "monday": 0,
    "mon": 0,
    "вівторок": 1,
    "вівторка": 1,
    "tuesday": 1,
    "tue": 1,
    "середа": 2,
    "середи": 2,
    "середу": 2,
    "wednesday": 2,
    "wed": 2,
    "четвер": 3,
    "четверга": 3,
    "thursday": 3,
    "thu": 3,
    "пятниця": 4,
    "пятниці": 4,
    "пятницю": 4,
    "friday": 4,
    "fri": 4,
    "субота": 5,
    "суботи": 5,
    "суботу": 5,
    "saturday": 5,
    "sat": 5,
    "неділя": 6,
    "неділі": 6,
    "неділю": 6,
    "sunday": 6,
    "sun": 6,
}
_DATE = re.compile(
    r"^(?P<day>\d{1,2})\.(?P<month>\d{1,2})(?:\.(?P<year>\d{2}|\d{4}))?"
    r"(?:\s+(?P<hour>\d{1,2}):(?P<minute>\d{2}))?$"
)


@dataclass(frozen=True, slots=True)
class WorkItem:
    id: int
    chat_id: int
    thread_id: int
    created_by: int
    visibility: str
    title: str
    status: str
    assignee_user_id: int | None
    progress_note: str | None
    blocker_note: str | None
    depends_on_id: int | None
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None
    due_at: datetime | None = None
    due_has_time: bool = False
    due_reminded_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class WorkAsk:
    """One parsed /todo command or named phrase. ``action`` is the verb to run."""

    action: str
    item_id: int | None = None
    title: str | None = None
    note: str | None = None
    status: str | None = None
    assignee_token: str | None = None
    depends_on_id: int | None = None
    clear_dependency: bool = False
    due_text: str | None = None
    clear_due: bool = False


def default_visibility(chat_type: str) -> str:
    """Groups share the list. A private chat keeps the person's own items."""
    return "chat" if chat_type in GROUP_TYPES else "private"


def clip_title(value: str) -> str:
    return _SPACE.sub(" ", (value or "").strip())[:TITLE_MAX]


def clip_note(value: str) -> str:
    return _SPACE.sub(" ", (value or "").strip())[:NOTE_MAX]


def can_view(item: WorkItem, user_id: int) -> bool:
    if item.visibility == "chat":
        return True
    return user_id in {item.created_by, item.assignee_user_id}


def can_edit(item: WorkItem, user_id: int) -> bool:
    return user_id in {item.created_by, item.assignee_user_id}


@dataclass(frozen=True, slots=True)
class DueMoment:
    """One resolved due date. ``at`` is timezone-aware UTC."""

    at: datetime
    has_time: bool


def fold_due_text(value: str) -> str:
    return _SPACE.sub(" ", _APOSTROPHE.sub("", (value or "").strip())).casefold()


def kyiv_now(now: datetime) -> datetime:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(DUE_ZONE)


def parse_due_text(raw: str | None, now: datetime) -> DueMoment | str | None:
    """Resolve a due phrase.

    Returns a ``DueMoment``, ``\"clear\"``, or ``None`` when the text is not a date.
    """
    text = fold_due_text(raw or "")
    if not text:
        return None
    if text in _CLEAR_DUE:
        return "clear"
    local_now = kyiv_now(now)
    today = local_now.date()
    day: date | None = None
    clock: time | None = None

    if text in _TODAY:
        day = today
    elif text in _TOMORROW:
        day = today + timedelta(days=1)
    elif text in _WEEKDAYS:
        day = _next_weekday(today, _WEEKDAYS[text])
    else:
        matched = _DATE.fullmatch(text)
        if matched is None:
            return None
        year_raw = matched.group("year")
        month = int(matched.group("month"))
        day_num = int(matched.group("day"))
        if year_raw is None:
            day = _next_matching_day(today, month, day_num)
            if day is None:
                return None
        else:
            year = int(year_raw)
            if year < 100:
                year += 2000
            try:
                day = date(year, month, day_num)
            except ValueError:
                return None
        if matched.group("hour") is not None:
            hour = int(matched.group("hour"))
            minute = int(matched.group("minute"))
            if hour > 23 or minute > 59:
                return None
            clock = time(hour, minute)

    if clock is None:
        local = datetime.combine(day, time(0, 0), tzinfo=DUE_ZONE)
        return DueMoment(at=local.astimezone(timezone.utc), has_time=False)
    local = datetime.combine(day, clock, tzinfo=DUE_ZONE)
    return DueMoment(at=local.astimezone(timezone.utc), has_time=True)


def due_reminder_at(item: WorkItem) -> datetime | None:
    """When the one due reminder may fire. Date-only items wait until 09:00 Kyiv."""
    if item.due_at is None:
        return None
    due_at = item.due_at
    if due_at.tzinfo is None:
        due_at = due_at.replace(tzinfo=timezone.utc)
    if item.due_has_time:
        return due_at.astimezone(timezone.utc)
    local_due = due_at.astimezone(DUE_ZONE)
    local = datetime.combine(local_due.date(), DUE_REMINDER_CLOCK, tzinfo=DUE_ZONE)
    return local.astimezone(timezone.utc)


def due_reminder_is_ready(item: WorkItem, now: datetime) -> bool:
    if item.status not in OPEN_STATUSES or item.due_reminded_at is not None:
        return False
    moment = due_reminder_at(item)
    if moment is None:
        return False
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now >= moment


def due_is_overdue(item: WorkItem, now: datetime) -> bool:
    if item.due_at is None or item.status not in OPEN_STATUSES:
        return False
    local_now = kyiv_now(now)
    due_at = item.due_at
    if due_at.tzinfo is None:
        due_at = due_at.replace(tzinfo=timezone.utc)
    local_due = due_at.astimezone(DUE_ZONE)
    if item.due_has_time:
        return local_now > local_due
    return local_now.date() > local_due.date()


def format_due_stamp(item: WorkItem, *, now: datetime | None = None) -> str | None:
    if item.due_at is None:
        return None
    due_at = item.due_at
    if due_at.tzinfo is None:
        due_at = due_at.replace(tzinfo=timezone.utc)
    local = due_at.astimezone(DUE_ZONE)
    stamp = local.strftime("%d.%m %H:%M") if item.due_has_time else local.strftime("%d.%m")
    year_now = kyiv_now(now).year if now is not None else local.year
    if local.year != year_now:
        stamp = (
            local.strftime("%d.%m.%Y %H:%M") if item.due_has_time else local.strftime("%d.%m.%Y")
        )
    return stamp


def _next_weekday(today: date, weekday: int) -> date:
    delta = (weekday - today.weekday()) % 7
    return today + timedelta(days=delta)


def _next_matching_day(today: date, month: int, day_num: int) -> date | None:
    """Next valid ``month``/``day_num`` on or after ``today``, including leap days."""
    for year in range(today.year, today.year + 8):
        try:
            candidate = date(year, month, day_num)
        except ValueError:
            continue
        if candidate >= today:
            return candidate
    return None


def dependency_cycle(item_id: int, depends_on_id: int, edges: dict[int, int | None]) -> bool:
    """True when pointing ``item_id`` at ``depends_on_id`` would loop."""
    if item_id == depends_on_id:
        return True
    seen: set[int] = set()
    current: int | None = depends_on_id
    while current is not None:
        if current == item_id or current in seen:
            return True
        seen.add(current)
        current = edges.get(current)
    return False


def parse_todo_command(raw: str | None) -> WorkAsk:
    """Parse the text after ``/todo``. Empty args list the open shared items."""
    text = _SPACE.sub(" ", (raw or "").strip())
    if not text:
        return WorkAsk(action="list")
    lowered = text.casefold()
    if lowered in {"done", "closed", "готові", "закриті", "закрите"}:
        return WorkAsk(action="list_done")
    if lowered in {"help", "?", "довідка"}:
        return WorkAsk(action="usage")

    add = re.match(
        r"^(?:add|create|додати|додай|створи)\s+(.+)$",
        text,
        re.IGNORECASE,
    )
    if add:
        title = clip_title(add.group(1))
        return WorkAsk(action="create", title=title) if title else WorkAsk(action="usage")

    numbered = re.match(rf"^{_ITEM}(?:\s+(.*))?$", text)
    if numbered:
        item_id = int(numbered.group(1))
        rest = (numbered.group(2) or "").strip()
        if not rest:
            return WorkAsk(action="show", item_id=item_id)
        return _parse_item_rest(item_id, rest)

    title = clip_title(text)
    return WorkAsk(action="create", title=title) if title else WorkAsk(action="usage")


def parse_work_phrase(text: str | None) -> WorkAsk | None:
    """Match a clear work-list phrase. Ordinary chat stays unmatched."""
    cleaned = _SPACE.sub(" ", YUKO.strip(text or "")).strip(" \t,.:;!?-")
    if not cleaned:
        return None
    lowered = cleaned.casefold()

    if re.fullmatch(
        r"(?:список справ|список todo|що в списку|покажи справи|todo list|work list|show todos)",
        lowered,
    ):
        return WorkAsk(action="list")
    if re.fullmatch(
        r"(?:закриті справи|готові справи|closed todos|done todos)",
        lowered,
    ):
        return WorkAsk(action="list_done")

    created = re.match(
        r"^(?:додай|запиши|створи)\s+(?:справу|todo)\s*:?\s*(.+)$",
        cleaned,
        re.IGNORECASE,
    ) or re.match(
        r"^(?:add|create)\s+(?:a\s+)?(?:todo|work item)\s*:?\s*(.+)$",
        cleaned,
        re.IGNORECASE,
    ) or re.match(
        r"^(?:нова справа|new todo)\s*:?\s*(.+)$",
        cleaned,
        re.IGNORECASE,
    )
    if created:
        title = clip_title(created.group(1))
        return WorkAsk(action="create", title=title) if title else None

    cancel = re.match(
        rf"^(?:скасуй|скасувати|cancel)\s+(?:справу|todo)\s*{_ITEM}$",
        cleaned,
        re.IGNORECASE,
    )
    if cancel:
        return WorkAsk(action="cancel", item_id=int(cancel.group(1)))

    close = re.match(
        rf"^(?:закрий|закрити|close)\s+(?:справу|todo)\s*{_ITEM}$",
        cleaned,
        re.IGNORECASE,
    ) or re.match(
        rf"^(?:справа|todo)\s*{_ITEM}\s+(?:готова|готово|done|closed)$",
        cleaned,
        re.IGNORECASE,
    )
    if close:
        return WorkAsk(action="close", item_id=int(close.group(1)))

    depend = re.match(
        rf"^(?:справа|todo)\s*{_ITEM}\s+(?:залежить від|depends on)\s*{_ITEM}$",
        cleaned,
        re.IGNORECASE,
    )
    if depend:
        return WorkAsk(
            action="depend",
            item_id=int(depend.group(1)),
            depends_on_id=int(depend.group(2)),
        )

    assign = re.match(
        rf"^(?:признач|assign)\s+(?:справу|todo)\s*{_ITEM}\s+(?:на|to)\s+(.+)$",
        cleaned,
        re.IGNORECASE,
    ) or re.match(
        rf"^(?:справу|справа|todo)\s*{_ITEM}\s+(?:взяла|взяв|бере|takes|assigned to)\s+(.+)$",
        cleaned,
        re.IGNORECASE,
    )
    if assign:
        token = assign.group(2).strip(" .")
        return WorkAsk(action="assign", item_id=int(assign.group(1)), assignee_token=token) if token else None

    doing = re.match(
        rf"^(?:справа|todo)\s*{_ITEM}\s+(?:в роботі|doing)$",
        cleaned,
        re.IGNORECASE,
    )
    if doing:
        return WorkAsk(action="status", item_id=int(doing.group(1)), status="doing")

    blocked = re.match(
        rf"^(?:справа|todo)\s*{_ITEM}\s*:\s*(.+)$",
        cleaned,
        re.IGNORECASE,
    ) or re.match(
        rf"^(?:справа|todo)\s*{_ITEM}\s+(?:заблокована|блокер|blocked)\s*:?\s*(.+)$",
        cleaned,
        re.IGNORECASE,
    )
    if blocked:
        note = clip_note(blocked.group(2))
        return WorkAsk(action="block", item_id=int(blocked.group(1)), note=note) if note else None

    progress = re.match(
        rf"^(?:справа|todo)\s*{_ITEM}\s+(?:прогрес|progress)\s*:?\s*(.+)$",
        cleaned,
        re.IGNORECASE,
    )
    if progress:
        note = clip_note(progress.group(2))
        return WorkAsk(action="progress", item_id=int(progress.group(1)), note=note) if note else None

    due = re.match(
        rf"^(?:справа|todo)\s*{_ITEM}\s+(?:до|due|термін|дедлайн)\s+(.+)$",
        cleaned,
        re.IGNORECASE,
    )
    if due:
        due_text = due.group(2).strip()
        if fold_due_text(due_text) in _CLEAR_DUE:
            return WorkAsk(action="due", item_id=int(due.group(1)), clear_due=True)
        return WorkAsk(action="due", item_id=int(due.group(1)), due_text=due_text)

    clear_due = re.match(
        rf"^(?:справа|todo)\s*{_ITEM}\s+(?:без дати|без терміну)$",
        cleaned,
        re.IGNORECASE,
    )
    if clear_due:
        return WorkAsk(action="due", item_id=int(clear_due.group(1)), clear_due=True)

    show = re.fullmatch(rf"(?:справа|todo)\s*{_ITEM}", cleaned, re.IGNORECASE)
    if show:
        return WorkAsk(action="show", item_id=int(show.group(1)))
    return None


def looks_like_work_ask(text: str | None) -> bool:
    return parse_work_phrase(text) is not None


def _parse_item_rest(item_id: int, rest: str) -> WorkAsk:
    lowered = rest.casefold()
    if lowered in {"done", "close", "готово", "готова", "закрий", "закрити"}:
        return WorkAsk(action="close", item_id=item_id)
    if lowered in {"cancel", "cancelled", "скасуй", "скасувати"}:
        return WorkAsk(action="cancel", item_id=item_id)
    if lowered in {"open", "відкрита", "відкрити"}:
        return WorkAsk(action="status", item_id=item_id, status="open")
    if lowered in {"doing", "в роботі", "беру"}:
        return WorkAsk(action="status", item_id=item_id, status="doing")
    if lowered in {"unblock", "розблок", "розблокуй"}:
        return WorkAsk(action="unblock", item_id=item_id)
    if lowered in {"blocked", "block", "блок"}:
        return WorkAsk(action="usage", item_id=item_id)

    progress = re.match(r"^(?:progress|прогрес)\s+(.+)$", rest, re.IGNORECASE)
    if progress:
        return WorkAsk(action="progress", item_id=item_id, note=clip_note(progress.group(1)))

    block = re.match(r"^(?:block|блокер|блок)\s+(.+)$", rest, re.IGNORECASE)
    if block:
        return WorkAsk(action="block", item_id=item_id, note=clip_note(block.group(1)))

    if lowered in {"assign", "признач"}:
        return WorkAsk(action="assign", item_id=item_id, assignee_token="")
    assign = re.match(r"^(?:assign|признач)\s+(.+)$", rest, re.IGNORECASE)
    if assign:
        return WorkAsk(action="assign", item_id=item_id, assignee_token=assign.group(1).strip())

    depend = re.match(rf"^(?:depends|depend|залежить)\s+(?:on\s+|від\s+)?{_ITEM}$", rest, re.IGNORECASE)
    if depend:
        return WorkAsk(action="depend", item_id=item_id, depends_on_id=int(depend.group(1)))
    if lowered in {"depends none", "depend none", "залежить ні", "без залежності"}:
        return WorkAsk(action="depend", item_id=item_id, clear_dependency=True)

    due = re.match(r"^(?:due|термін|дедлайн)(?:\s+(.+))?$", rest, re.IGNORECASE)
    if due:
        due_text = (due.group(1) or "").strip()
        if not due_text:
            return WorkAsk(action="due", item_id=item_id, due_text="")
        if fold_due_text(due_text) in _CLEAR_DUE:
            return WorkAsk(action="due", item_id=item_id, clear_due=True)
        return WorkAsk(action="due", item_id=item_id, due_text=due_text)

    return WorkAsk(action="usage", item_id=item_id)
