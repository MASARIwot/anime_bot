"""Context polls: draft, correct, confirm, then send a native Telegram poll."""

from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from yuko.agents.deps import AgentDeps
from yuko.agents.poll import PollDrafter
from yuko.domain.poll import OPTION_MAX, PollDraft, PollPrompt, normalize_draft
from yuko.domain.poll_topic import (
    draft_matches_ask,
    named_poll_draft,
    poll_ask_uses_recent_chat,
)
from yuko.domain.turn import OutgoingMessage, TurnRequest, TurnResult
from yuko.domain.view import Button, CallbackOutcome, Screen
from yuko.domain.watch import PendingAction
from yuko.i18n import catalog
from yuko.repositories.messages import MessageRepository
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.services.memory import callback_data

logger = logging.getLogger(__name__)

ACTION_TTL = timedelta(hours=6)
SEND_COOLDOWN = timedelta(seconds=90)
CONTEXT_LIMIT = 16

_BOT_NOISE = re.compile(
    r"@?\b(?:yuko|юко|yoko|youko|юка|йоко)(?:_bot)?\b",
    re.IGNORECASE,
)
_POLL_NOUN = re.compile(
    r"\b(?:опитування|голосування|polls?)\b",
    re.IGNORECASE,
)
_ASK_VERB = re.compile(
    r"\b(?:зроби|зробимо|створи|запусти|кинь|давай|проведи|можеш|"
    r"make|create|start|run|draft)\b",
    re.IGNORECASE,
)
_VOTE_ASK = re.compile(
    r"\b(?:проголосуймо|проголосуємо|голосуємо|let'?s vote|vote on)\b",
    re.IGNORECASE,
)
_EXACT_PREFIX = re.compile(
    r"^(?:зроби(?:мо)?|створи|запусти|кинь|давай|проведи|make|create|start|run)?\s*"
    r"(?:опитування|голосування|poll)\s*[:\-–]\s*",
    re.IGNORECASE,
)
_OPTIONS_LABEL = re.compile(
    r"(?:варіанти|варианты|options)\s*[:\-–]\s*(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_NUMBERED = re.compile(r"^\s*(?:\d+[\).\:]|[-*•]|[a-dA-D][\).\:])\s+(.+)$")
_DISCUSS = re.compile(
    r"\b(?:було|була|були|цікав|результат|підсумок|was|were|result)\b",
    re.IGNORECASE,
)
_CONFIRM_WORDS = frozenset(
    {"так", "надсилай", "надсилаймо", "шли", "ок", "окей", "yes", "send", "ok", "okay", "confirm"}
)
_CANCEL_WORDS = frozenset(
    {"ні", "не треба", "скасуй", "скасувати", "cancel", "no", "stop", "reject"}
)
_MENU_WORD = re.compile(r"\b(?:меню|menu)\b", re.IGNORECASE)
_BUTTON_WORD = re.compile(r"\b(?:кнопк\w*|кнопочк\w*|buttons?)\b", re.IGNORECASE)
_PHOTO_WORD = re.compile(
    r"\b(?:фото|фотк\w*|картинк\w*|зображен\w*|photos?|pictures?|images?|постери?|posters?)\b",
    re.IGNORECASE,
)
_OPTION_ADD = re.compile(
    r"^(?:а\s+як\s+же|а\s+як\s+щодо|а\s+що\s+(?:з|про|щодо)|"
    r"додай(?:те)?|додати|ще\s+(?:варіант|опці\w*)|"
    r"what about|how about|add)\s+(.+)$",
    re.IGNORECASE,
)
_POLL_SENT_CLAIM = re.compile(
    r"(?:надіслала опитування|poll sent|i sent (?:the |a )?poll)",
    re.IGNORECASE,
)

POLL_KINDS = frozenset({"poll_draft", "poll_send", "poll_fix", "poll_cancel", "poll_fix_reply"})


class PollClient(Protocol):
    async def send_poll(
        self,
        *,
        chat_id: int,
        question: str,
        options: tuple[str, ...],
        thread_id: int = 0,
        is_anonymous: bool = False,
        reply_to_message_id: int | None = None,
    ) -> int: ...


def escape(value: str) -> str:
    return html.escape(value or "", quote=False)


def _clean_ask(text: str, *, keep_lines: bool = False) -> str:
    cleaned = _BOT_NOISE.sub(" ", text or "")
    cleaned = cleaned.lstrip(" ,.:;!—-")
    if keep_lines:
        lines = [" ".join(line.split()) for line in cleaned.splitlines()]
        return "\n".join(line for line in lines if line).strip()
    return " ".join(cleaned.split()).strip()


def looks_like_poll_ask(text: str) -> bool:
    """True when the user is asking Yuko to make a poll, not merely mentioning one."""
    cleaned = _clean_ask(text)
    if not cleaned:
        return False
    lower = cleaned.casefold()
    if _DISCUSS.search(cleaned) and not _ASK_VERB.search(cleaned) and ":" not in cleaned:
        return False
    if _EXACT_PREFIX.search(cleaned) or lower.startswith(("опитування:", "голосування:", "poll:")):
        return True
    if _VOTE_ASK.search(cleaned):
        return True
    if looks_like_button_menu_ask(cleaned):
        return True
    if not _POLL_NOUN.search(cleaned):
        return False
    if _ASK_VERB.search(cleaned):
        return True
    if "будь ласка" in lower or "please" in lower:
        return True
    return cleaned.endswith("?") and len(cleaned) <= 80


def looks_like_button_menu_ask(text: str) -> bool:
    """True when the user wants a chat menu with inline buttons, not the café drink list."""
    cleaned = _clean_ask(text)
    if not cleaned:
        return False
    if not _MENU_WORD.search(cleaned) or not _BUTTON_WORD.search(cleaned):
        return False
    if _ASK_VERB.search(cleaned) or _PHOTO_WORD.search(cleaned) or "текст" in cleaned.casefold():
        return True
    return "button" in cleaned.casefold() or "кноп" in cleaned.casefold()


def wants_poll_photo(text: str) -> bool:
    return bool(_PHOTO_WORD.search(_clean_ask(text) or text or ""))


def looks_like_poll_option_add(text: str) -> bool:
    """True when a follow-up adds one more choice to an open poll or button menu."""
    cleaned = _clean_ask(text)
    if not cleaned:
        return False
    return _OPTION_ADD.match(cleaned) is not None


def added_poll_option(text: str) -> str | None:
    cleaned = _clean_ask(text)
    match = _OPTION_ADD.match(cleaned)
    if match is None:
        return None
    option = match.group(1).strip(" \t.?!…")
    option = " ".join(option.split())
    if not option or len(option) > OPTION_MAX:
        return None
    return option


def claims_poll_sent(text: str) -> bool:
    return bool(_POLL_SENT_CLAIM.search(text or ""))


def parse_exact_poll(text: str, *, language: str = "uk") -> PollDraft | None:
    """Return a draft only when the ask already gives a question and 2–6 options."""
    cleaned = _clean_ask(text, keep_lines=True)
    if not cleaned:
        return None
    flat = " ".join(cleaned.split())
    body = _EXACT_PREFIX.sub("", cleaned, count=1).strip() or cleaned
    if body == cleaned:
        stripped = _EXACT_PREFIX.sub("", flat, count=1).strip()
        if stripped and stripped != flat:
            body = stripped
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    options: list[str] = []
    question_lines: list[str] = []
    labeled = _OPTIONS_LABEL.search(body)
    if labeled:
        question_part = body[: labeled.start()].strip(" :-\n")
        question_part = _EXACT_PREFIX.sub("", question_part, count=1).strip()
        raw_options = labeled.group(1)
        split = re.split(r"[,;/|]| та | and ", raw_options)
        options = [item.strip(" .") for item in split if item.strip(" .")]
        question_lines = [question_part] if question_part else []
    elif len(lines) >= 3:
        for line in lines:
            numbered = _NUMBERED.match(line)
            if numbered:
                options.append(numbered.group(1).strip())
            elif not options:
                question_lines.append(line)
        if len(options) < 2:
            return None
    else:
        slash = re.split(r"\s+/\s+", body)
        if len(slash) >= 3 and "?" in slash[0]:
            question_lines = [slash[0].strip()]
            options = [item.strip(" .") for item in slash[1:] if item.strip(" .")]
        else:
            return None
    question = " ".join(question_lines).strip(" :")
    question = _EXACT_PREFIX.sub("", question, count=1).strip()
    if question.casefold() in {"опитування", "голосування", "poll"}:
        return None
    return normalize_draft(question, options, language=language)


def is_confirm_text(text: str) -> bool:
    return _clean_ask(text).casefold() in _CONFIRM_WORDS


def is_cancel_text(text: str) -> bool:
    return _clean_ask(text).casefold() in _CANCEL_WORDS


def poll_ask_key(text: str) -> str:
    """Stable key for an accidental repeat of the same poll request."""
    return _clean_ask(text).casefold()


def poll_draft_key(draft: PollDraft) -> str:
    """Stable key for an accidental double-send of the same draft."""
    options = "|".join(option.casefold() for option in draft.options)
    return f"{draft.question.casefold()}|{options}"


def poll_copy_language(draft: PollDraft | None, fallback: str) -> str:
    """Prefer the draft language so a Latin confirm word cannot flip copy to English."""
    if draft is not None and draft.language in {"uk", "en"}:
        return draft.language
    return fallback if fallback in {"uk", "en"} else "uk"


@dataclass(frozen=True, slots=True)
class _PollSendMark:
    sent_at: datetime
    ask_key: str
    draft_key: str


class PollSpamGuard:
    """Short cooldown for the same ask or the same draft, not for a new poll."""

    def __init__(self) -> None:
        self._last_send: dict[int, _PollSendMark] = {}
        self._noted_ask: dict[int, str] = {}

    def note_ask(self, chat_id: int, ask_key: str) -> None:
        if ask_key:
            self._noted_ask[chat_id] = ask_key

    def cooling_ask(self, chat_id: int, ask_key: str, *, now: datetime | None = None) -> bool:
        mark = self._recent(chat_id, now=now)
        return mark is not None and bool(ask_key) and mark.ask_key == ask_key

    def cooling_draft(self, chat_id: int, draft_key: str, *, now: datetime | None = None) -> bool:
        mark = self._recent(chat_id, now=now)
        return mark is not None and bool(draft_key) and mark.draft_key == draft_key

    def mark(
        self,
        chat_id: int,
        *,
        draft_key: str,
        ask_key: str | None = None,
        now: datetime | None = None,
    ) -> None:
        stamped = now or datetime.now(timezone.utc)
        remembered = ask_key or self._noted_ask.get(chat_id) or ""
        self._last_send[chat_id] = _PollSendMark(
            sent_at=stamped,
            ask_key=remembered,
            draft_key=draft_key,
        )

    def _recent(self, chat_id: int, *, now: datetime | None = None) -> _PollSendMark | None:
        mark = self._last_send.get(chat_id)
        if mark is None:
            return None
        current = now or datetime.now(timezone.utc)
        sent_at = mark.sent_at
        if sent_at.tzinfo is None:
            sent_at = sent_at.replace(tzinfo=timezone.utc)
        if current - sent_at >= SEND_COOLDOWN:
            return None
        return mark


class PollService:
    def __init__(
        self,
        pending: PendingActionRepository,
        messages: MessageRepository,
        drafter: PollDrafter,
        client: PollClient | None = None,
        spam: PollSpamGuard | None = None,
    ) -> None:
        self._pending = pending
        self._messages = messages
        self._drafter = drafter
        self._client = client
        self._spam = spam or PollSpamGuard()

    def set_client(self, client: PollClient) -> None:
        self._client = client

    async def drop_open(self, request: TurnRequest) -> None:
        """Close this user's open poll draft without a cancel reply."""
        await self._close_open(request.chat_id, request.user_id, request.thread_id)

    async def start(
        self,
        request: TurnRequest,
        *,
        language: str,
        context: str = "",
        deps: AgentDeps | None = None,
    ) -> TurnResult:
        strings = catalog(language)
        ask_key = poll_ask_key(request.text)
        if self._spam.cooling_ask(request.chat_id, ask_key):
            return self._text_result(request, language, strings.POLL_WAIT, kind="poll")
        open_action = await self._open_poll_action(request.chat_id, request.user_id, request.thread_id)
        if open_action is not None:
            open_draft = PollDraft.from_payload(open_action.payload)
            stored_ask = _payload_ask_key(open_action.payload)
            if open_draft is not None and stored_ask and stored_ask == ask_key:
                await self._close_open(request.chat_id, request.user_id, request.thread_id)
                prompt = await self._draft_prompt(
                    request,
                    open_draft,
                    language,
                    ask_key=ask_key,
                    wants_photo=wants_poll_photo(request.text)
                    or _payload_wants_photo(open_action.payload),
                )
                return self._prompt_result(request, language, prompt)
            await self._close_open(request.chat_id, request.user_id, request.thread_id)
        self._spam.note_ask(request.chat_id, ask_key)
        exact = parse_exact_poll(request.text, language=language)
        if exact is not None:
            return await self._send_now(request, exact, language)
        recent = context or await self.recent_context(request.chat_id, request.thread_id)
        draft = await self._make_draft(
            ask=request.text,
            context=recent,
            language=language,
            deps=deps or self._deps(request, language, recent),
        )
        if draft is None:
            return self._text_result(request, language, strings.POLL_NEED_OPTIONS, kind="poll")
        prompt = await self._draft_prompt(
            request,
            draft,
            language,
            ask_key=ask_key,
            wants_photo=wants_poll_photo(request.text),
        )
        return self._prompt_result(request, language, prompt)

    async def chat_has_open_menu(self, chat_id: int, thread_id: int) -> bool:
        return await self._open_chat_poll_action(chat_id, thread_id) is not None

    async def menu_wants_photo(self, chat_id: int, thread_id: int) -> bool:
        action = await self._open_chat_poll_action(chat_id, thread_id)
        if action is not None and _payload_wants_photo(action.payload):
            return True
        return await self._recent_wants_photo(chat_id, thread_id)

    async def recently_requested_menu(self, chat_id: int, thread_id: int) -> bool:
        try:
            rows = await self._messages.recent_in_thread(chat_id, thread_id or 0, limit=CONTEXT_LIMIT)
        except Exception:
            logger.exception("Failed loading recent poll requests")
            return False
        for row in rows:
            if row.role == "user" and looks_like_poll_ask(row.content or ""):
                return True
            if row.role == "assistant" and "чернетка опитування" in (row.content or "").casefold():
                return True
        return False

    async def _recent_wants_photo(self, chat_id: int, thread_id: int) -> bool:
        try:
            rows = await self._messages.recent_in_thread(chat_id, thread_id or 0, limit=CONTEXT_LIMIT)
        except Exception:
            return False
        return any(row.role == "user" and wants_poll_photo(row.content or "") for row in rows)

    async def apply_option_followup(
        self,
        request: TurnRequest,
        *,
        language: str,
        deps: AgentDeps | None = None,
    ) -> TurnResult | None:
        """Publish an updated draft when someone adds an option in chat."""
        if not looks_like_poll_option_add(request.text):
            return None
        open_action = await self._open_chat_poll_action(request.chat_id, request.thread_id)
        requested = open_action is not None or await self.recently_requested_menu(
            request.chat_id, request.thread_id
        )
        if not requested:
            return None
        current = PollDraft.from_payload(open_action.payload) if open_action is not None else None
        owner_id = (
            open_action.owner_user_id
            if open_action is not None and open_action.owner_user_id is not None
            else request.user_id
        )
        language = poll_copy_language(current, language)
        recent = await self.recent_context(request.chat_id, request.thread_id)
        draft = await self._make_draft(
            ask=request.text,
            context=recent,
            language=language,
            deps=deps or self._deps(request, language, recent),
            correction=request.text,
            current=current,
        )
        draft = _with_added_option(draft or current, request.text, language=language)
        if draft is None:
            if current is None:
                return None
            draft = current
        wants_photo = (
            wants_poll_photo(request.text)
            or _payload_wants_photo(open_action.payload if open_action is not None else None)
            or await self._recent_wants_photo(request.chat_id, request.thread_id)
        )
        if open_action is not None and open_action.owner_user_id is not None:
            await self._close_open(request.chat_id, open_action.owner_user_id, request.thread_id)
        else:
            await self._close_chat(request.chat_id, request.thread_id)
        prompt = await self._draft_prompt_ids(
            chat_id=request.chat_id,
            user_id=owner_id,
            thread_id=request.thread_id,
            draft=draft,
            language=language,
            ask_key=_payload_ask_key(open_action.payload if open_action is not None else None),
            wants_photo=wants_photo,
        )
        return self._prompt_result(request, language, prompt)

    async def recent_context(self, chat_id: int, thread_id: int) -> str:
        try:
            rows = await self._messages.recent_in_thread(chat_id, thread_id or 0, limit=CONTEXT_LIMIT)
        except Exception:
            logger.exception("Failed loading recent context for a poll")
            return ""
        lines: list[str] = []
        for row in reversed(rows):
            content = (row.content or "").strip()
            if content:
                lines.append(content)
        return "\n".join(lines)

    async def bind_prompts(
        self,
        prompt_ids: tuple[str, ...],
        message_id: int,
        reply_id: str | None = None,
        reply_message_id: int | None = None,
    ) -> None:
        for action_id in prompt_ids:
            await self._pending.set_prompt_message_id(action_id, message_id)
        if reply_id and reply_message_id is not None:
            await self._pending.set_prompt_message_id(reply_id, reply_message_id)
        elif reply_id:
            await self._pending.set_prompt_message_id(reply_id, message_id)

    async def handle_reply(self, request: TurnRequest, action, language: str) -> TurnResult:
        draft = PollDraft.from_payload(action.payload)
        language = poll_copy_language(draft, language)
        if action.owner_user_id not in {None, request.user_id}:
            return self._text_result(request, language, catalog(language).CALLBACK_NOT_YOURS, kind="poll")
        text = (request.text or "").strip()
        if is_cancel_text(text):
            await self._close_open(request.chat_id, request.user_id, request.thread_id)
            return self._text_result(request, language, catalog(language).POLL_CANCELLED, kind="poll")
        if is_confirm_text(text) and draft is not None:
            await self._close_open(request.chat_id, request.user_id, request.thread_id)
            return await self._send_now(request, draft, language)
        if looks_like_poll_ask(text):
            await self._close_open(request.chat_id, request.user_id, request.thread_id)
            return await self.start(request, language=language)
        await self._close_open(request.chat_id, request.user_id, request.thread_id)
        exact = parse_exact_poll(text, language=language)
        if exact is None and draft is not None:
            option_only = _option_correction(text, language=language)
            if option_only is not None:
                exact = normalize_draft(draft.question, option_only, language=language)
        if exact is None:
            recent = await self.recent_context(request.chat_id, request.thread_id)
            exact = await self._make_draft(
                ask=request.text,
                context=recent,
                language=language,
                deps=self._deps(request, language, recent),
                correction=text,
                current=draft,
            )
        if exact is None:
            prompt_draft = draft or PollDraft(question="", options=(), language=language)
            if draft is None:
                return self._text_result(request, language, catalog(language).POLL_NEED_OPTIONS, kind="poll")
            prompt = await self._draft_prompt(
                request,
                prompt_draft,
                language,
                ask_key=_payload_ask_key(action.payload),
                retry=True,
                wants_photo=_payload_wants_photo(action.payload),
            )
            return self._prompt_result(request, language, prompt)
        prompt = await self._draft_prompt(
            request,
            exact,
            language,
            ask_key=_payload_ask_key(action.payload),
            wants_photo=_payload_wants_photo(action.payload) or wants_poll_photo(request.text),
        )
        return self._prompt_result(request, language, prompt)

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
        draft = PollDraft.from_payload(payload)
        if draft is None:
            return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)
        if kind == "poll_cancel" or verb in {"no", "cancel"}:
            await self._close_open(chat_id, actor_id, thread_id)
            return CallbackOutcome(edit=Screen(text=strings.POLL_CANCELLED), changed=True)
        if kind == "poll_fix" or verb == "fix":
            await self._close_open(chat_id, actor_id, thread_id)
            prompt = await self._draft_prompt_ids(
                chat_id=chat_id,
                user_id=actor_id,
                thread_id=thread_id,
                draft=draft,
                language=language,
                ask_key=_payload_ask_key(payload),
                ask_fix=True,
                wants_photo=_payload_wants_photo(payload),
            )
            return CallbackOutcome(
                edit=Screen(text=strings.POLL_FIX_WAIT),
                prompt=prompt.force_reply,
                prompt_ids=prompt.prompt_ids,
                reply_prompt_id=prompt.reply_id,
                changed=True,
            )
        if kind == "poll_send" or verb in {"yes", "send"}:
            request = TurnRequest(
                chat_id=chat_id,
                user_id=actor_id,
                chat_type="group",
                thread_id=thread_id,
                text="",
            )
            await self._close_open(chat_id, actor_id, thread_id)
            sent = await self._send_now(request, draft, poll_copy_language(draft, language))
            if sent.kind == "poll_sent":
                return CallbackOutcome(
                    edit=Screen(text=strings.POLL_SENT),
                    changed=True,
                    toast=strings.POLL_SENT_TOAST,
                )
            text = sent.messages[0].text if sent.messages else strings.POLL_SEND_FAILED
            return CallbackOutcome(edit=Screen(text=text), changed=True, toast=text, alert=True)
        return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)

    async def _make_draft(
        self,
        *,
        ask: str,
        context: str,
        language: str,
        deps: AgentDeps,
        correction: str | None = None,
        current: PollDraft | None = None,
    ) -> PollDraft | None:
        try:
            drafted = await self._drafter.draft(
                ask=ask,
                context=context,
                language=language,
                deps=deps,
                correction=correction,
                current=current,
            )
        except Exception:
            logger.warning("Poll draft model failed")
            drafted = None
        drafted_ok = (
            normalize_draft(drafted.question, drafted.options, language=language)
            if drafted is not None
            else None
        )
        if drafted_ok is not None and (correction or draft_matches_ask(ask, drafted_ok)):
            return drafted_ok
        if correction is None:
            topic = named_poll_draft(ask, language=language)
            if topic is not None:
                return topic
        return _fallback_draft(
            context,
            ask=ask,
            language=language,
            current=current,
            correction=correction,
        )

    async def _send_now(self, request: TurnRequest, draft: PollDraft, language: str) -> TurnResult:
        language = poll_copy_language(draft, language)
        strings = catalog(language)
        if self._client is None:
            return self._text_result(request, language, strings.POLL_SEND_FAILED, kind="poll")
        draft_key = poll_draft_key(draft)
        if self._spam.cooling_draft(request.chat_id, draft_key):
            return self._text_result(request, language, strings.POLL_WAIT, kind="poll")
        try:
            await self._client.send_poll(
                chat_id=request.chat_id,
                question=draft.question,
                options=draft.options,
                thread_id=request.thread_id,
                is_anonymous=False,
                reply_to_message_id=request.telegram_message_id,
            )
        except Exception:
            logger.warning("Poll send failed for chat %s", request.chat_id)
            return self._text_result(request, language, strings.POLL_SEND_FAILED, kind="poll")
        ask_key = poll_ask_key(request.text) if looks_like_poll_ask(request.text) else None
        self._spam.mark(request.chat_id, draft_key=draft_key, ask_key=ask_key)
        return self._text_result(request, language, strings.POLL_SENT, kind="poll_sent")

    async def _draft_prompt(
        self,
        request: TurnRequest,
        draft: PollDraft,
        language: str,
        *,
        ask_key: str = "",
        retry: bool = False,
        wants_photo: bool = False,
    ) -> PollPrompt:
        return await self._draft_prompt_ids(
            chat_id=request.chat_id,
            user_id=request.user_id,
            thread_id=request.thread_id,
            draft=draft,
            language=language,
            ask_key=ask_key,
            retry=retry,
            wants_photo=wants_photo,
        )

    async def _draft_prompt_ids(
        self,
        *,
        chat_id: int,
        user_id: int,
        thread_id: int,
        draft: PollDraft,
        language: str,
        ask_key: str = "",
        retry: bool = False,
        ask_fix: bool = False,
        wants_photo: bool = False,
    ) -> PollPrompt:
        strings = catalog(language)
        expires = datetime.now(timezone.utc) + ACTION_TTL
        payload = draft.as_payload()
        if ask_key:
            payload["ask_key"] = ask_key
        if wants_photo:
            payload["wants_photo"] = True
        send = await self._pending.add(
            kind="poll_send",
            chat_id=chat_id,
            owner_user_id=user_id,
            thread_id=thread_id,
            expires_at=expires,
            payload=payload,
        )
        fix = await self._pending.add(
            kind="poll_fix",
            chat_id=chat_id,
            owner_user_id=user_id,
            thread_id=thread_id,
            expires_at=expires,
            payload=payload,
        )
        cancel = await self._pending.add(
            kind="poll_cancel",
            chat_id=chat_id,
            owner_user_id=user_id,
            thread_id=thread_id,
            expires_at=expires,
            payload=payload,
        )
        reply = await self._pending.add(
            kind="poll_fix_reply" if ask_fix else "poll_draft",
            chat_id=chat_id,
            owner_user_id=user_id,
            thread_id=thread_id,
            expires_at=expires,
            payload=payload,
        )
        lines = [
            strings.POLL_RETRY if retry else strings.POLL_DRAFT,
            f"<b>{escape(draft.question)}</b>",
        ]
        for index, option in enumerate(draft.options, start=1):
            lines.append(f"{index}. {escape(option)}")
        lines.append(strings.POLL_DRAFT_HINT)
        screen = Screen(
            text="\n".join(lines),
            rows=(
                (
                    Button(strings.POLL_SEND, callback_data(send.id, "yes"), style="success"),
                    Button(strings.POLL_FIX, callback_data(fix.id, "fix")),
                    Button(strings.POLL_CANCEL, callback_data(cancel.id, "no"), style="danger"),
                ),
            ),
        )
        force = None
        reply_id = reply.id
        prompt_ids = (send.id, fix.id, cancel.id, reply.id)
        if ask_fix:
            force = Screen(
                text=strings.POLL_FIX_PROMPT,
                force_reply=True,
                force_reply_placeholder=strings.POLL_FIX_PLACEHOLDER,
            )
            screen = Screen(text=strings.POLL_FIX_WAIT)
        return PollPrompt(
            screen=screen,
            prompt_ids=prompt_ids,
            reply_id=reply_id,
            force_reply=force,
        )

    async def _open_poll_action(
        self, chat_id: int, user_id: int, thread_id: int
    ) -> PendingAction | None:
        found = []
        for kind in POLL_KINDS:
            for action in await self._pending.list_open_for_owner(user_id, kind=kind):
                if action.chat_id == chat_id and action.thread_id == thread_id:
                    found.append(action)
        if not found:
            return None
        found.sort(key=lambda action: action.created_at)
        return found[0]

    async def _open_chat_poll_action(self, chat_id: int, thread_id: int) -> PendingAction | None:
        found: list[PendingAction] = []
        for kind in POLL_KINDS:
            found.extend(await self._pending.list_open_in_chat(chat_id, thread_id, kind=kind))
        if not found:
            return None
        found.sort(key=lambda action: action.created_at)
        drafts = [action for action in found if action.kind in {"poll_draft", "poll_fix_reply"}]
        return (drafts or found)[0]

    async def _close_open(self, chat_id: int, user_id: int, thread_id: int) -> None:
        for kind in POLL_KINDS:
            for action in await self._pending.list_open_for_owner(user_id, kind=kind):
                if action.chat_id == chat_id and action.thread_id == thread_id:
                    await self._pending.consume_if_owner(action.id, user_id)

    async def _close_chat(self, chat_id: int, thread_id: int) -> None:
        for kind in POLL_KINDS:
            for action in await self._pending.list_open_in_chat(chat_id, thread_id, kind=kind):
                await self._pending.consume(action.id)

    def _deps(self, request: TurnRequest, language: str, context: str) -> AgentDeps:
        return AgentDeps(
            chat_id=request.chat_id,
            user_id=request.user_id,
            chat_type=request.chat_type,
            language=language,
            recalled_context=context,
        )

    def _text_result(self, request: TurnRequest, language: str, text: str, *, kind: str) -> TurnResult:
        return TurnResult(
            kind=kind,
            messages=(OutgoingMessage(text=text),),
            chat_id=request.chat_id,
            thread_id=request.thread_id,
            user_id=request.user_id,
            language=language,
            steps=("poll",),
            chat_type=request.chat_type,
        )

    def _prompt_result(self, request: TurnRequest, language: str, prompt: PollPrompt) -> TurnResult:
        return TurnResult(
            kind="poll",
            messages=(OutgoingMessage(text=prompt.screen.text, html=prompt.screen.html),),
            chat_id=request.chat_id,
            thread_id=request.thread_id,
            user_id=request.user_id,
            language=language,
            steps=("poll",),
            chat_type=request.chat_type,
            screen=prompt.screen,
            poll_prompt=prompt,
        )


def _option_correction(text: str, *, language: str) -> tuple[str, ...] | None:
    cleaned = _clean_ask(text)
    if not cleaned:
        return None
    labeled = _OPTIONS_LABEL.search(cleaned)
    raw = labeled.group(1) if labeled else cleaned
    if "\n" in raw:
        options = []
        for line in raw.splitlines():
            numbered = _NUMBERED.match(line.strip())
            options.append((numbered.group(1) if numbered else line).strip())
        options = [item for item in options if item]
    else:
        options = [item.strip(" .") for item in re.split(r"[,;/|]", raw) if item.strip(" .")]
    draft = normalize_draft("tmp", options, language=language)
    if draft is None:
        return None
    return draft.options


def _payload_ask_key(payload: dict[str, Any] | None) -> str:
    if not payload:
        return ""
    return str(payload.get("ask_key") or "")


def _payload_wants_photo(payload: dict[str, Any] | None) -> bool:
    return bool(payload and payload.get("wants_photo"))


def _with_added_option(
    draft: PollDraft | None,
    followup: str,
    *,
    language: str,
) -> PollDraft | None:
    option = added_poll_option(followup)
    if draft is None:
        return None
    if not option:
        return draft
    existing = {item.casefold() for item in draft.options}
    if option.casefold() in existing:
        return draft
    if len(draft.options) >= 6:
        return draft
    return normalize_draft(draft.question, (*draft.options, option), language=language)


def _fallback_draft(
    context: str,
    *,
    ask: str = "",
    language: str,
    current: PollDraft | None,
    correction: str | None,
) -> PollDraft | None:
    if correction:
        parsed = parse_exact_poll(correction, language=language)
        if parsed is not None:
            return parsed
        options = _option_correction(correction, language=language)
        if options and current is not None:
            return normalize_draft(current.question, options, language=language)
        if looks_like_poll_ask(correction):
            topic = named_poll_draft(correction, language=language)
            if topic is not None:
                return topic
    if current is None and ask and not poll_ask_uses_recent_chat(ask):
        return named_poll_draft(ask, language=language)
    snippets: list[str] = []
    for line in (context or "").splitlines():
        item = line.strip()
        if not item or looks_like_poll_ask(item):
            continue
        if 2 <= len(item) <= OPTION_MAX:
            snippets.append(item)
    question = current.question if current is not None else (
        "Що обираємо?" if language != "en" else "What should we pick?"
    )
    return normalize_draft(question, snippets[-6:], language=language)
