"""Maintenance posts and chat-lifecycle alarms."""

from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from datetime import timedelta

from yuko.repositories.chats import ChatRepository
from yuko.repositories.ops import OpsRepository
from yuko.settings import ConfigLoader

logger = logging.getLogger(__name__)

DEDUP_WINDOW = timedelta(minutes=10)
REPEAT_THRESHOLD = 3

_SECRET = re.compile(
    r"(sk-[A-Za-z0-9_\-]{8,})"
    r"|(\d{6,}:[A-Za-z0-9_\-]{20,})"
    r"|(postgres(?:ql)?(?:\+asyncpg)?://[^\s]+)"
    r"|((?:bot[_-]?token|api[_-]?key|password|authorization)\s*[:=]\s*\S+)",
    re.IGNORECASE,
)
_QUOTED = re.compile(r"[\"'«»].*?[\"'«»]", re.DOTALL)

_GONE = (
    "bot was kicked",
    "bot is not a member",
    "bot was blocked",
    "bot was blocked by the user",
    "chat not found",
    "group chat was deactivated",
    "peer_id_invalid",
    "bot is not a member of the",
    "kicked from",
    "have no rights to send",
)

_ALARM_LABELS = {
    "added": "Yuko додано до чату",
    "left": "Yuko вийшла або її прибрали з чату",
    "kicked": "Yuko вигнали з чату",
    "promoted": "Yuko підвищено до адміністратора",
    "demoted": "Yuko понижено з адміністратора",
    "lost_delete_rights": "Yuko втратила право видаляти повідомлення",
    "detected": "повідомлення з чату, позначеного як покинутий, без події про вступ",
    "gone": "чат позначено як покинутий після помилки надсилання",
    "foreign_bot": "до чату додано іншого бота",
    "join_burst": "підозрілий сплеск вступів до чату",
    "bot_join_request": "запит на вступ від бота",
}


@dataclass(frozen=True, slots=True)
class OpsNotice:
    chat_id: int
    text: str


def escape(value: str) -> str:
    return html.escape(value or "", quote=False)


def redact(text: str) -> str:
    cleaned = _SECRET.sub("[redacted]", text or "")
    cleaned = _QUOTED.sub("[omitted]", cleaned)
    cleaned = " ".join(cleaned.split())
    return cleaned[:160]


def safe_error_detail(error: BaseException | str, *, error_class: str | None = None) -> str:
    if isinstance(error, BaseException):
        name = error_class or type(error).__name__
        message = redact(str(error))
    else:
        name = error_class or "Error"
        message = redact(error)
    if not message:
        return name
    return f"{name}: {message}"


def looks_like_departure(error_text: str) -> bool:
    lowered = (error_text or "").lower()
    return any(marker in lowered for marker in _GONE)


def telegram_deep_link(chat_id: int, message_id: int | None = None) -> str:
    """Build a Telegram deep link to a chat or a specific message.

    Private supergroups/channels use ``t.me/c/<id>/…`` (strip the ``-100`` prefix).
    Basic groups fall back to ``tg://openmessage`` with chat_id + message_id.
    """
    raw = str(int(chat_id))
    if raw.startswith("-100"):
        internal = raw[4:]
        if message_id is not None:
            return f"https://t.me/c/{internal}/{int(message_id)}"
        return f"https://t.me/c/{internal}"
    if message_id is not None:
        return f"tg://openmessage?chat_id={int(chat_id)}&message_id={int(message_id)}"
    return f"tg://openmessage?chat_id={int(chat_id)}"


def alarm_location_html(
    *,
    chat_id: int,
    title: str | None,
    chat_type: str,
    message_id: int | None = None,
) -> str:
    """HTML body lines naming the chat and linking to chat / message."""
    link = telegram_deep_link(chat_id, message_id)
    lines = [
        f"Чат: <code>{int(chat_id)}</code>",
        f"Назва: {escape(title or '—')}",
        f"Тип: {escape(chat_type or '—')}",
        f'Посилання: <a href="{escape(link)}">{escape(link)}</a>',
    ]
    if message_id is not None:
        lines.insert(3, f"Повідомлення: <code>{int(message_id)}</code>")
    return "\n".join(lines)


def membership_events(
    *,
    old_status: str,
    new_status: str,
    old_admin: bool,
    new_admin: bool,
    old_can_delete: bool,
    new_can_delete: bool,
) -> list[str]:
    """Classify one membership change into alarm events."""
    events: list[str] = []
    present = {"member", "administrator", "restricted", "creator"}
    absent = {"left", "kicked"}
    if new_status in present and old_status in absent:
        events.append("added")
    if new_status == "left" and old_status not in {"left"}:
        events.append("left")
    if new_status == "kicked" and old_status != "kicked":
        events.append("kicked")
    if new_admin and not old_admin and new_status in present:
        events.append("promoted")
    if old_admin and not new_admin and new_status in present:
        events.append("demoted")
    if old_can_delete and not new_can_delete and (new_admin or old_admin):
        events.append("lost_delete_rights")
    return events


class OpsService:
    """Operational posts. Message bodies, prompts, and secrets stay out."""

    def __init__(
        self,
        ops: OpsRepository,
        config: ConfigLoader,
        chats: ChatRepository | None = None,
    ) -> None:
        self._ops = ops
        self._config = config
        self._chats = chats
        self._openai_failures = 0
        self._database_failures = 0
        self._sender = None

    def set_sender(self, sender) -> None:
        self._sender = sender

    async def publish(self, notice: OpsNotice | None) -> OpsNotice | None:
        if notice is not None and self._sender is not None:
            try:
                await self._sender(notice)
            except Exception:
                logger.info("Operational notice publish failed")
        return notice

    def _operational_ids(self) -> set[int]:
        ids = {
            self._config.moderation_chat_id,
            self._config.maintenance_chat_id,
            self._config.alarm_chat_id,
        }
        if self._config.feedback_chat_id is not None:
            ids.add(self._config.feedback_chat_id)
        return ids

    async def _claim(self, kind: str, chat_id: int | None, detail: str) -> bool:
        try:
            claim = getattr(self._ops, "claim_event", None)
            if claim is not None:
                return await claim(
                    kind=kind,
                    chat_id=chat_id,
                    detail=detail[:240],
                    within=DEDUP_WINDOW,
                )
            if await self._ops.has_recent_event(kind, chat_id, within=DEDUP_WINDOW):
                return False
            await self._ops.add_event(kind=kind, chat_id=chat_id, detail=detail[:240])
            return True
        except Exception:
            logger.warning("Could not record ops event %s", kind)
            return True

    def maintenance_text(self, kind: str, detail: str) -> str:
        return (
            "<b>Обслуговування</b>\n"
            f"Подія: {escape(kind)}\n"
            f"{escape(detail)}"
        )

    async def maintenance(
        self,
        kind: str,
        detail: str,
        *,
        chat_id: int | None = None,
        force: bool = False,
    ) -> OpsNotice | None:
        safe = redact(detail) if detail else kind
        if not force and not await self._claim(f"maint:{kind}", chat_id, safe):
            return None
        if force:
            try:
                await self._ops.add_event(kind=f"maint:{kind}", chat_id=chat_id, detail=safe[:240])
            except Exception:
                logger.warning("Could not record maintenance event %s", kind)
        logger.info("Maintenance notice %s", kind)
        return OpsNotice(chat_id=self._config.maintenance_chat_id, text=self.maintenance_text(kind, safe))

    async def maintenance_error(
        self,
        kind: str,
        error: BaseException,
        *,
        chat_id: int | None = None,
        force: bool = False,
    ) -> OpsNotice | None:
        return await self.maintenance(kind, safe_error_detail(error), chat_id=chat_id, force=force)

    async def handler_error(self, error: BaseException) -> OpsNotice | None:
        if _is_database_error(error):
            return await self.note_database_error(error)
        if _is_model_error(error):
            return await self.note_openai_error(error)
        return await self.maintenance_error("handler_error", error)

    async def note_openai_error(self, error: BaseException) -> OpsNotice | None:
        self._openai_failures += 1
        if self._openai_failures < REPEAT_THRESHOLD:
            return None
        self._openai_failures = 0
        return await self.maintenance_error("openai_error", error)

    def note_openai_success(self) -> None:
        self._openai_failures = 0

    async def note_database_error(self, error: BaseException) -> OpsNotice | None:
        self._database_failures += 1
        if self._database_failures < REPEAT_THRESHOLD:
            return None
        self._database_failures = 0
        return await self.maintenance_error("database_error", error)

    def note_database_success(self) -> None:
        self._database_failures = 0

    async def watch_paused(self, *, task_id: int, chat_id: int | None, error_class: str) -> OpsNotice | None:
        detail = f"watch task {int(task_id)} paused after failures ({redact(error_class)})"
        return await self.maintenance("watch_paused", detail, chat_id=chat_id)

    async def startup_failure(self, kind: str, error: BaseException) -> OpsNotice:
        detail = safe_error_detail(error)
        try:
            await self._ops.add_event(kind=f"maint:{kind}", chat_id=None, detail=detail[:240])
        except Exception:
            logger.warning("Could not record startup maintenance event %s", kind)
        logger.info("Startup maintenance notice %s", kind)
        return OpsNotice(
            chat_id=self._config.maintenance_chat_id,
            text=self.maintenance_text(kind, detail),
        )

    def startup_failure_text(self, kind: str, error: BaseException) -> str:
        return self.maintenance_text(kind, safe_error_detail(error))

    async def alarm(
        self,
        kind: str,
        *,
        chat_id: int,
        title: str | None,
        chat_type: str,
        message_id: int | None = None,
    ) -> OpsNotice | None:
        if kind not in _ALARM_LABELS:
            return None
        if not await self._claim(f"alarm:{kind}", chat_id, kind):
            return None
        label = _ALARM_LABELS[kind]
        location = alarm_location_html(
            chat_id=chat_id,
            title=title,
            chat_type=chat_type,
            message_id=message_id,
        )
        text = f"<b>Подія в чаті</b>\n{location}\nПодія: {escape(label)}"
        logger.info("Alarm %s for chat %s", kind, chat_id)
        return OpsNotice(chat_id=self._config.alarm_chat_id, text=text)

    async def suspicious_join(
        self,
        kind: str,
        *,
        chat_id: int,
        title: str | None,
        chat_type: str,
        detail: str,
        message_id: int | None = None,
    ) -> OpsNotice | None:
        """Alarm chat notice for a bot join, bot join request, or join burst."""
        if kind not in {"foreign_bot", "join_burst", "bot_join_request"}:
            return None
        if chat_type not in {"group", "supergroup"}:
            return None
        if chat_id in self._operational_ids():
            return None
        if not await self._claim(f"alarm:{kind}", chat_id, detail or kind):
            return None
        label = _ALARM_LABELS[kind]
        location = alarm_location_html(
            chat_id=chat_id,
            title=title,
            chat_type=chat_type,
            message_id=message_id,
        )
        extra = escape(detail) if detail else ""
        text = f"<b>Подія в чаті</b>\n{location}\nПодія: {escape(label)}"
        if extra:
            text = f"{text}\nДеталі: {extra}"
        logger.info("Alarm %s for chat %s", kind, chat_id)
        return OpsNotice(chat_id=self._config.alarm_chat_id, text=text)

    async def detected(
        self,
        *,
        chat_id: int,
        title: str | None,
        chat_type: str,
        message_id: int | None = None,
        prior_status: str | None = None,
    ) -> OpsNotice | None:
        """Alarm only when a left/kicked chat is active again without a join event.

        A missing chats row (cold DB / first sight) is bootstrapped silently — that is
        not evidence that a human poster is a bot, and must not page ops.
        """
        if chat_type not in {"group", "supergroup"}:
            return None
        if chat_id in self._operational_ids():
            return None
        if prior_status not in {"left", "kicked"}:
            return None
        return await self.alarm(
            "detected",
            chat_id=chat_id,
            title=title,
            chat_type=chat_type,
            message_id=message_id,
        )

    async def note_send_failure(self, chat_id: int, error_text: str) -> OpsNotice | None:
        if not looks_like_departure(error_text):
            return None
        if chat_id in self._operational_ids():
            return None
        title = None
        chat_type = "group"
        if self._chats is not None:
            chat = await self._chats.get(chat_id)
            if chat is not None:
                title = chat.title
                chat_type = chat.chat_type
                if chat.status != "left":
                    await self._chats.set_membership(chat_id, status="left")
            else:
                await self._chats.upsert(
                    chat_id=chat_id,
                    chat_type=chat_type,
                    title=title,
                    status="left",
                )
                await self._chats.set_membership(chat_id, status="left")
        return await self.alarm("gone", chat_id=chat_id, title=title, chat_type=chat_type)


def _is_database_error(error: BaseException) -> bool:
    name = type(error).__name__
    module = type(error).__module__ or ""
    return "sqlalchemy" in module or "asyncpg" in module or name in {"DBAPIError", "OperationalError"}


def _is_model_error(error: BaseException) -> bool:
    module = type(error).__module__ or ""
    return "openai" in module or type(error).__name__ in {"APIError", "APIConnectionError", "RateLimitError"}
