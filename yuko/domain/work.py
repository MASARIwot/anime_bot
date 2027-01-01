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
_LIST_ASK = (
    r"(?:список справ|список todo|список задач|список завдань|список робіт|"
    r"що в списку|що по справах|що по задачах|що по завданнях|"
    r"покажи справи|покажи задачі|покажи завдання|покажи список|"
    r"покажи список і прогрес|покажи список та прогрес|"
    r"прогрес|покажи прогрес|який прогрес|прогрес справ|прогрес задач|прогрес завдань|"
    r"чому список порожній|чому список пустий|чому немає справ|чому список справ порожній|"
    r"todo list|work list|task list|show todos|show tasks|show the list|"
    r"show progress|progress|what's the progress|whats the progress|"
    r"render the list|show the list and progress|"
    r"why is the list empty|why is the todo list empty)"
)
_HALF = re.compile(r"наполовин\w*|half(?:way|[- ]done)?|50\s*%", re.IGNORECASE)
_DONE_WORD = re.compile(
    r"(?<!\w)(?:готов(?:а|е|ий|і|о)?|закінч\w*|заверш\w*|finished|done|completed|complete)(?!\w)",
    re.IGNORECASE,
)
_DOING_WORD = re.compile(r"в роботі|doing|in progress", re.IGNORECASE)
_STEP_PATTERNS: tuple[tuple[str, re.Pattern[str], str, str], ...] = (
    ("translation", re.compile(r"переклад\w*|translat\w*", re.IGNORECASE), "Переклад", "Translation"),
    (
        "dubbing",
        re.compile(r"озвуч\w*|дубляж\w*|\bdub(?:bing|bed|s)?\b", re.IGNORECASE),
        "Озвучка",
        "Dubbing",
    ),
    (
        "publishing",
        re.compile(r"публікац\w*|опублік\w*|publish\w*", re.IGNORECASE),
        "Публікація",
        "Publishing",
    ),
)
_WORK_VERB = (
    r"зробив|зробила|зробили|робить|роблять|бере|беруть|взяв|взяла|взяли|"
    r"закінчив|закінчила|закінчили|завершив|завершила|завершили|"
    r"finished|completed|did|does|by|for"
)
_SEQUENCE = re.compile(r"(?<!\w)(?:потім|далі|then|next|спочатку)(?!\w)", re.IGNORECASE)
_CLAUSE_LEAD = re.compile(r"^(?:спочатку|потім|далі|then|next)\s+", re.IGNORECASE)
_DISCOURSE_LEAD = re.compile(
    r"^(?:добре|гаразд|окей|ок|так|ну|слухай|слухайте|дивись|коротше|отже|"
    r"please|okay|ok|well|so|hey|hi|hello|anyway)\s*,\s*",
    re.IGNORECASE,
)
_ASSIGN_FILLER = r"(?:вже|уже|already|наполовин\w*|half(?:way|[- ]done)?|ще|still)"
_IMPERATIVE_STEP = re.compile(
    r"^(?:переклади|перекладіть|озвуч|озвучте|опублікуй|опублікуйте|"
    r"translate|publish|dub)\b",
    re.IGNORECASE,
)
_ROLE_STEP = (
    (re.compile(r"перекладач\w*|translator", re.IGNORECASE), "translation"),
    (re.compile(r"озвучувач\w*|дублер\w*|dubber", re.IGNORECASE), "dubbing"),
)
_CLAUSE_SPLIT = re.compile(r"[;\n]+|(?<=[.!?])\s+")
_THEN_SPLIT = re.compile(r"\s+(?:потім|далі|then|next)\s+", re.IGNORECASE)
_NAME = re.compile(r"@?[A-Za-zА-Яа-яІіЇїЄєҐґ']{2,}")
_NAME_SEP = r"(?:\s*,\s*(?:(?:і|й|та|and)\s+)?|\s+(?:і|й|та|and)\s+)"
_PEOPLE = rf"{_NAME.pattern}(?:{_NAME_SEP}{_NAME.pattern})*"
_ASSIGN_AFTER = re.compile(rf"(?:{_WORK_VERB})\s+(.+)$", re.IGNORECASE)
_ASSIGN_BEFORE = re.compile(
    rf"^({_PEOPLE})\s*,?(?:\s+{_ASSIGN_FILLER})*\s+(?:{_WORK_VERB})(?!\w)",
    re.IGNORECASE,
)
_NAME_STEP_VERB = re.compile(
    rf"^({_PEOPLE})\s*,?\s+.+\s+(?:{_WORK_VERB})\s*$",
    re.IGNORECASE,
)
_WORK_VERB_WORD = re.compile(rf"^(?:{_WORK_VERB})$", re.IGNORECASE)
_ASSIGN_DASH = re.compile(r"[—–\-:]\s*(.+)$")
_TWO_PEOPLE = re.compile(
    r"двоє|двох|двома|двоє людей|two people|two persons|group of two",
    re.IGNORECASE,
)
_NAME_STOP = frozenset(
    {
        "юко",
        "yuko",
        "youko",
        "серіал",
        "серіалу",
        "series",
        "треба",
        "потім",
        "далі",
        "then",
        "next",
        "спочатку",
        "by",
        "for",
        "from",
        "with",
        "група",
        "людей",
        "люди",
        "people",
        "person",
        "наполовину",
        "half",
        "один",
        "одна",
        "одне",
        "one",
        "готово",
        "готова",
        "done",
        "the",
        "and",
        "і",
        "й",
        "та",
        "це",
        "this",
        "that",
        "нотатку",
        "note",
        "claim",
        "issue",
        "is",
        "are",
        "was",
        "it",
        "ти",
        "ты",
        "ви",
        "вы",
        "you",
        "please",
        "okay",
        "добре",
        "гаразд",
        "слухай",
    }
)
_CASE_ENDINGS = ("", "а", "я", "у", "ю", "і", "ї", "е", "ою", "ею", "ові", "еві", "ом", "ем", "ої", "ій")
_UPDATE_FILLER = frozenset(
    {
        "юко",
        "yuko",
        "вже",
        "уже",
        "already",
        "свій",
        "свою",
        "свій",
        "крок",
        "step",
        "роботу",
        "роботу",
        "справу",
        "item",
        "the",
        "his",
        "her",
        "її",
        "його",
        "свою",
        "частину",
        "part",
        "спочатку",
        "by",
        "for",
        "from",
        "with",
    }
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


@dataclass(frozen=True, slots=True)
class WorkPlanItem:
    """One step extracted from a spoken multi-step plan. No I/O."""

    title: str
    step_key: str | None
    assignee_tokens: tuple[str, ...]
    copies: int
    status: str
    progress_note: str | None
    stage: int


@dataclass(frozen=True, slots=True)
class WorkPlan:
    """A plan that must become separate shared work items."""

    items: tuple[WorkPlanItem, ...]


@dataclass(frozen=True, slots=True)
class WorkProgressUpdate:
    """A later status line that should change matching open items."""

    assignee_tokens: tuple[str, ...]
    step_key: str | None
    status: str | None
    progress_note: str | None
    only_one_open: bool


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

    if re.fullmatch(_LIST_ASK, lowered):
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
    return (
        parse_work_phrase(text) is not None
        or parse_work_plan(text) is not None
        or parse_work_progress_update(text) is not None
    )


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


def names_match(stored: str, spoken: str) -> bool:
    """True when a spoken first name is the stored name or a short case form."""
    left = (stored or "").casefold().lstrip("@").strip()
    right = (spoken or "").casefold().lstrip("@").strip()
    if not left or not right:
        return False
    if left == right:
        return True
    stem = left[:-1] if left[-1] in "аяиьй" and len(left) >= 3 else left
    if len(stem) < 2:
        return False
    return right in {stem + ending for ending in _CASE_ENDINGS}


def step_title(step_key: str, language: str) -> str:
    for key, _pattern, uk_title, en_title in _STEP_PATTERNS:
        if key == step_key:
            return en_title if language == "en" else uk_title
    return step_key


def parse_work_plan(text: str | None) -> WorkPlan | None:
    """Turn a multi-step spoken plan into separate items. Ordinary chat stays unmatched."""
    if parse_work_phrase(text) is not None:
        return None
    cleaned = _SPACE.sub(" ", YUKO.strip(text or "")).strip()
    if not cleaned:
        return None
    language = "uk" if re.search(r"[А-Яа-яІіЇїЄєҐґ]", cleaned) else "en"
    parsed: list[WorkPlanItem] = []
    for stage, clause in enumerate(_plan_clauses(cleaned)):
        item = _parse_plan_clause(clause, language=language, stage=stage)
        if item is not None:
            parsed.append(item)
    if len(parsed) < 2:
        return None
    kept = _drop_superseded_steps(parsed)
    if len(kept) < 2:
        return None
    has_assignee = any(item.assignee_tokens or item.copies > 1 for item in kept)
    has_progress = any(item.progress_note or item.status != "open" for item in kept)
    if not (_SEQUENCE.search(cleaned) or has_assignee or has_progress):
        return None
    return WorkPlan(items=tuple(kept))


def parse_work_progress_update(text: str | None) -> WorkProgressUpdate | None:
    """Match a later status line. The service decides whether open items exist."""
    if parse_work_phrase(text) is not None or parse_work_plan(text) is not None:
        return None
    cleaned = _SPACE.sub(" ", YUKO.strip(text or "")).strip(" \t,.:;!?-")
    if not cleaned:
        return None
    half = _HALF.search(cleaned) is not None
    done = _DONE_WORD.search(cleaned) is not None
    doing = _DOING_WORD.search(cleaned) is not None
    if not (half or done or doing):
        return None
    step_key = _step_key(cleaned) or _role_step(cleaned)
    names = _assignee_tokens(cleaned)
    spoken = tuple(name for name in names if not name.startswith("@"))
    handles = tuple(name for name in names if name.startswith("@"))
    if spoken and handles and step_key and _handle_trails_step(cleaned, step_key):
        names = spoken
    leftover = _update_leftover(cleaned, names, step_key)
    if leftover:
        return None
    if not names and step_key is None:
        return None
    status = "doing" if half or doing else "done"
    note = None
    if half:
        note = "half done" if not re.search(r"[А-Яа-яІіЇїЄєҐґ]", cleaned) else "наполовину"
        status = "doing"
    return WorkProgressUpdate(
        assignee_tokens=names,
        step_key=step_key,
        status=status,
        progress_note=note,
        only_one_open=bool(names) and step_key is None,
    )


def _plan_clauses(text: str) -> list[str]:
    clauses: list[str] = []
    for part in _CLAUSE_SPLIT.split(text):
        for bit in _THEN_SPLIT.split(part):
            cleaned = _strip_spoken_lead(bit)
            if cleaned:
                clauses.append(cleaned)
    return clauses


def _parse_plan_clause(clause: str, *, language: str, stage: int) -> WorkPlanItem | None:
    step_key = _step_key(clause)
    names = _assignee_tokens(clause)
    copies = 2 if _TWO_PEOPLE.search(clause) and len(names) < 2 else 1
    if step_key is None:
        return None
    if _IMPERATIVE_STEP.search(clause) and not names and copies == 1:
        return None
    title = step_title(step_key, language)
    half = _HALF.search(clause) is not None
    done = _DONE_WORD.search(clause) is not None and not half
    status = "doing" if half else ("done" if done else "open")
    note = "наполовину" if half and language == "uk" else ("half done" if half else None)
    return WorkPlanItem(
        title=title,
        step_key=step_key,
        assignee_tokens=names,
        copies=max(copies, len(names) or 1),
        status=status,
        progress_note=note,
        stage=stage,
    )


def _drop_superseded_steps(items: list[WorkPlanItem]) -> list[WorkPlanItem]:
    named_keys = {item.step_key for item in items if item.step_key and item.assignee_tokens}
    kept: list[WorkPlanItem] = []
    for item in items:
        if item.step_key in named_keys and not item.assignee_tokens and item.copies == 1:
            continue
        kept.append(item)
    return kept


def _step_key(text: str) -> str | None:
    for key, pattern, _uk, _en in _STEP_PATTERNS:
        if pattern.search(text):
            return key
    return None


def _role_step(text: str) -> str | None:
    for pattern, key in _ROLE_STEP:
        if pattern.search(text):
            return key
    return None


def _kept_assignee_token(raw: str) -> str | None:
    bare = raw.lstrip("@")
    if not bare:
        return None
    if raw.startswith("@"):
        if bare.casefold() in {"юко", "yuko", "youko"}:
            return None
        return f"@{bare}"
    folded = bare.casefold()
    if folded in _NAME_STOP or folded in _UPDATE_FILLER:
        return None
    if _step_key(bare) or _role_step(bare):
        return None
    if _HALF.search(bare) or _DONE_WORD.search(bare) or _DOING_WORD.search(bare):
        return None
    if _WORK_VERB_WORD.search(bare):
        return None
    return bare


def _starts_with_assignee_verb(text: str) -> bool:
    cleaned = re.sub(r"^(?:і|й|та|and)\s+", "", text or "", flags=re.IGNORECASE)
    before = _ASSIGN_BEFORE.search(cleaned)
    if before is None:
        return False
    return any(_kept_assignee_token(raw) for raw in _NAME.findall(before.group(1)))


def _strip_spoken_lead(text: str) -> str:
    cleaned = (text or "").strip(" \t,.:;!?-")
    cleaned = _CLAUSE_LEAD.sub("", cleaned).strip(" \t,.:;!?-")
    while True:
        nxt = _DISCOURSE_LEAD.sub("", cleaned).strip(" \t,.:;!?-")
        if nxt == cleaned:
            break
        cleaned = nxt
    vocative = re.match(rf"^({_NAME.pattern})\s*,\s+(.+)$", cleaned)
    if vocative:
        lead = vocative.group(1)
        rest = vocative.group(2)
        lead_bare = lead.lstrip("@")
        if (
            not lead.startswith("@")
            and not _step_key(lead_bare)
            and not _role_step(lead_bare)
            and not _starts_with_assignee_verb(rest)
            and _tokens_from_cleaned(rest)
        ):
            cleaned = rest.strip(" \t,.:;!?-")
    return cleaned


def _tokens_from_cleaned(cleaned: str) -> tuple[str, ...]:
    chunks: list[str] = []
    dashed = _ASSIGN_DASH.search(cleaned)
    after = _ASSIGN_AFTER.search(cleaned)
    before = _ASSIGN_BEFORE.search(cleaned)
    if dashed:
        chunks.append(dashed.group(1))
    if before:
        chunks.append(before.group(1))
    named_step = _NAME_STEP_VERB.search(cleaned)
    if named_step:
        chunks.append(named_step.group(1))
    if after:
        chunks.append(after.group(1))
    if not chunks:
        leading = re.match(rf"^({_PEOPLE})\s*,?\s+", cleaned)
        if leading and _DONE_WORD.search(cleaned):
            chunks.append(leading.group(1))
    if _step_key(cleaned):
        tail = re.search(rf"(?:^|[\s,])({_PEOPLE})\s*$", cleaned)
        if tail:
            chunks.append(tail.group(1))
    tokens: list[str] = []
    for chunk in chunks:
        for raw in _NAME.findall(chunk or ""):
            token = _kept_assignee_token(raw)
            if token and token not in tokens:
                tokens.append(token)
    return tuple(tokens)


def _assignee_tokens(text: str) -> tuple[str, ...]:
    return _tokens_from_cleaned(_strip_spoken_lead(text))


def _update_leftover(text: str, names: tuple[str, ...], step_key: str | None) -> tuple[str, ...]:
    leftover: list[str] = []
    cleaned = _strip_spoken_lead(text)
    for raw in _NAME.findall(cleaned):
        token = raw.lstrip("@")
        folded = token.casefold()
        if any(names_match(name, token) or names_match(token, name) for name in names):
            continue
        if raw.startswith("@"):
            leftover.append(f"@{token}")
            continue
        if folded in _NAME_STOP or folded in _UPDATE_FILLER:
            continue
        if _step_key(token) or _role_step(token):
            continue
        if _HALF.search(token) or _DONE_WORD.search(token) or _DOING_WORD.search(token):
            continue
        if _WORK_VERB_WORD.search(token):
            continue
        leftover.append(token)
    if step_key is None and not names:
        return tuple(leftover) or ("?",)
    return tuple(leftover)


def _handle_trails_step(text: str, step_key: str) -> bool:
    cleaned = _strip_spoken_lead(text)
    step_at = None
    for key, pattern, _uk, _en in _STEP_PATTERNS:
        if key != step_key:
            continue
        found = pattern.search(cleaned)
        if found:
            step_at = found.end()
            break
    if step_at is None:
        return False
    return "@" in cleaned[step_at:]
