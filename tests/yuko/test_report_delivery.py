"""/report and /moderate acknowledge only after staff actually hold the case."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from aiogram.types import Chat, User

from yuko.domain.view import Screen
from yuko.i18n import en, uk
from yuko.services.reports import ReportCase
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers.commands import cmd_moderate, cmd_report
from yuko.telegram.handlers.staff import post_staff_case

GROUP_ID = -100
MODERATION_ID = -2001
REPORTED_MESSAGE_ID = 44


class _Message:
    def __init__(self, events: list[tuple], *, replied: bool = True) -> None:
        self._events = events
        self.from_user = User(id=7, is_bot=False, first_name="Оля", language_code="uk")
        self.chat = Chat(id=GROUP_ID, type="supergroup", title="Кафе")
        self.text = "/report образа"
        self.caption = None
        self.message_id = 50
        self.message_thread_id = None
        self.is_topic_message = False
        self.reply_to_message = (
            SimpleNamespace(
                text="ти дурень",
                caption=None,
                from_user=User(id=8, is_bot=False, first_name="Ігор"),
                message_id=REPORTED_MESSAGE_ID,
                date=datetime.now(timezone.utc),
            )
            if replied
            else None
        )

    async def reply(self, text: str, **_kwargs):
        self._events.append(("reply", text))
        return self


class _Bot:
    def __init__(
        self,
        events: list[tuple],
        *,
        send_fails: bool = False,
        forward_fails: bool = False,
    ) -> None:
        self._events = events
        self._send_fails = send_fails
        self._forward_fails = forward_fails

    async def get_chat_member(self, *_args, **_kwargs):
        raise RuntimeError("rights lookup is not under test")

    async def send_message(self, chat_id: int, text: str, **_kwargs):
        if self._send_fails:
            self._events.append(("send_failed", chat_id))
            raise RuntimeError("Bad Request: chat not found")
        self._events.append(("staff_post", chat_id))
        return SimpleNamespace(message_id=900)

    async def forward_message(self, chat_id: int, from_chat_id: int, message_id: int, **_kwargs):
        if self._forward_fails:
            raise RuntimeError("Bad Request: message to forward not found")
        self._events.append(("forward", chat_id, from_chat_id, message_id))
        return SimpleNamespace(message_id=901)


def _case(*, staff: bool = True) -> ReportCase:
    if not staff:
        return ReportCase(ack=uk.REPORT_NEED_REPLY)
    return ReportCase(
        ack=uk.REPORT_ACK,
        undelivered_ack=uk.REPORT_UNDELIVERED,
        report_id=12,
        staff_text="<b>Нова скарга</b>",
        screen=Screen(text="<b>Нова скарга</b>", html=True),
        moderation_chat_id=MODERATION_ID,
        reported_user_id=8,
        forward=True,
        forward_message_id=REPORTED_MESSAGE_ID,
    )


class _Reports:
    def __init__(self, events: list[tuple], case: ReportCase) -> None:
        self._events = events
        self._case = case
        self.posted: list[dict] = []
        self.forwards: list[dict] = []

    async def refresh_rights(self, *_args, **_kwargs) -> None:
        return None

    async def open_case(self, **_kwargs) -> ReportCase:
        return self._case

    async def open_mention_review_case(self, **_kwargs) -> ReportCase:
        return self._case

    async def remember_posted(self, **kwargs) -> None:
        self.posted.append(kwargs)

    async def remember_forward(self, **kwargs) -> None:
        self.forwards.append(kwargs)


class _Commands:
    async def language_for(self, *_args, **_kwargs) -> str:
        return "uk"


async def _run_report(*, bot: _Bot, reports: _Reports, message: _Message) -> None:
    await cmd_report(
        message,  # type: ignore[arg-type]
        SimpleNamespace(args="образа"),  # type: ignore[arg-type]
        _Commands(),  # type: ignore[arg-type]
        BotIdentity(id=99, username="mvsyukobot"),
        bot,  # type: ignore[arg-type]
        reports,  # type: ignore[arg-type]
    )


async def _run_moderate(*, bot: _Bot, reports: _Reports, message: _Message) -> None:
    await cmd_moderate(
        message,  # type: ignore[arg-type]
        SimpleNamespace(args=""),  # type: ignore[arg-type]
        _Commands(),  # type: ignore[arg-type]
        BotIdentity(id=99, username="mvsyukobot"),
        bot,  # type: ignore[arg-type]
        reports,  # type: ignore[arg-type]
    )


def _review_case(*, moderation_chat_id: int | None = MODERATION_ID) -> ReportCase:
    return ReportCase(
        ack=uk.REVIEW_ACK,
        undelivered_ack=uk.REVIEW_UNDELIVERED,
        report_id=13,
        staff_text="<b>Перевірка модерації</b>",
        screen=Screen(text="<b>Перевірка модерації</b>", html=True),
        moderation_chat_id=moderation_chat_id,
        reported_user_id=8,
        forward=True,
        forward_message_id=REPORTED_MESSAGE_ID,
    )


def _replies(events: list[tuple]) -> list[str]:
    return [event[1] for event in events if event[0] == "reply"]


@pytest.mark.asyncio
async def test_report_acks_only_after_staff_post_lands() -> None:
    events: list[tuple] = []
    reports = _Reports(events, _case())
    await _run_report(bot=_Bot(events), reports=reports, message=_Message(events))

    kinds = [event[0] for event in events]
    assert kinds == ["staff_post", "forward", "reply"]
    assert _replies(events) == [uk.REPORT_ACK]
    assert reports.posted == [{"report_id": 12, "chat_id": MODERATION_ID, "message_id": 900, "user_id": 8}]
    assert reports.forwards == [{"chat_id": MODERATION_ID, "message_id": 901, "user_id": 8}]


@pytest.mark.asyncio
async def test_failed_staff_post_is_logged_and_reporter_gets_honest_reply(caplog) -> None:
    events: list[tuple] = []
    reports = _Reports(events, _case())
    with caplog.at_level(logging.WARNING, logger="yuko.telegram.handlers.staff"):
        await _run_report(bot=_Bot(events, send_fails=True), reports=reports, message=_Message(events))

    assert _replies(events) == [uk.REPORT_UNDELIVERED]
    assert uk.REPORT_ACK not in _replies(events)
    assert reports.posted == []
    failures = [r for r in caplog.records if r.levelno >= logging.WARNING and "did not reach" in r.getMessage()]
    assert len(failures) == 1
    assert "12" in failures[0].getMessage()
    assert str(MODERATION_ID) in failures[0].getMessage()
    assert "RuntimeError" in failures[0].getMessage()


@pytest.mark.asyncio
async def test_failed_forward_after_staff_post_still_acks_and_logs(caplog) -> None:
    events: list[tuple] = []
    reports = _Reports(events, _case())
    with caplog.at_level(logging.WARNING, logger="yuko.telegram.handlers.staff"):
        await _run_report(bot=_Bot(events, forward_fails=True), reports=reports, message=_Message(events))

    assert [event[0] for event in events] == ["staff_post", "reply"]
    assert _replies(events) == [uk.REPORT_ACK]
    assert any("forward or bookkeeping failed" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_report_without_reply_only_prompts_and_posts_nothing() -> None:
    events: list[tuple] = []
    reports = _Reports(events, _case(staff=False))
    await _run_report(bot=_Bot(events), reports=reports, message=_Message(events, replied=False))

    assert events == [("reply", uk.REPORT_NEED_REPLY)]


@pytest.mark.asyncio
async def test_post_staff_case_reports_delivery() -> None:
    events: list[tuple] = []
    source = _Message(events)
    identity = BotIdentity(id=99, username="mvsyukobot")
    delivered = await post_staff_case(
        bot=_Bot(events),  # type: ignore[arg-type]
        reports=_Reports(events, _case()),  # type: ignore[arg-type]
        case=_case(),
        source=source,  # type: ignore[arg-type]
        bot_identity=identity,
    )
    failed = await post_staff_case(
        bot=_Bot(events, send_fails=True),  # type: ignore[arg-type]
        reports=_Reports(events, _case()),  # type: ignore[arg-type]
        case=_case(),
        source=source,  # type: ignore[arg-type]
        bot_identity=identity,
    )
    nothing = await post_staff_case(
        bot=_Bot(events),  # type: ignore[arg-type]
        reports=_Reports(events, _case(staff=False)),  # type: ignore[arg-type]
        case=_case(staff=False),
        source=source,  # type: ignore[arg-type]
        bot_identity=identity,
    )
    assert (delivered, failed, nothing) == (True, False, False)


def test_reply_for_never_claims_undelivered_report() -> None:
    case = _case()
    assert case.has_staff_post
    assert case.reply_for(delivered=True) == uk.REPORT_ACK
    assert case.reply_for(delivered=False) == uk.REPORT_UNDELIVERED
    assert not _case(staff=False).has_staff_post


def test_undelivered_copy_is_honest_in_both_languages() -> None:
    assert uk.REPORT_UNDELIVERED != uk.REPORT_ACK
    assert "модератор" in uk.REPORT_UNDELIVERED
    assert en.REPORT_UNDELIVERED != en.REPORT_ACK
    assert "moderators" in en.REPORT_UNDELIVERED


@pytest.mark.asyncio
async def test_moderate_acks_only_after_staff_post_lands() -> None:
    events: list[tuple] = []
    reports = _Reports(events, _review_case())
    await _run_moderate(bot=_Bot(events), reports=reports, message=_Message(events))

    assert [event[0] for event in events] == ["staff_post", "forward", "reply"]
    assert _replies(events) == [uk.REVIEW_ACK]
    assert reports.posted == [{"report_id": 13, "chat_id": MODERATION_ID, "message_id": 900, "user_id": 8}]


@pytest.mark.asyncio
async def test_moderate_failed_staff_post_is_logged_and_gets_honest_reply(caplog) -> None:
    events: list[tuple] = []
    reports = _Reports(events, _review_case())
    with caplog.at_level(logging.WARNING, logger="yuko.telegram.handlers.staff"):
        await _run_moderate(bot=_Bot(events, send_fails=True), reports=reports, message=_Message(events))

    assert _replies(events) == [uk.REVIEW_UNDELIVERED]
    assert uk.REVIEW_ACK not in _replies(events)
    assert reports.posted == []
    failures = [r for r in caplog.records if "did not reach" in r.getMessage()]
    assert len(failures) == 1
    assert "13" in failures[0].getMessage()


@pytest.mark.asyncio
async def test_moderate_failed_forward_after_staff_post_still_acks() -> None:
    events: list[tuple] = []
    reports = _Reports(events, _review_case())
    await _run_moderate(bot=_Bot(events, forward_fails=True), reports=reports, message=_Message(events))

    assert [event[0] for event in events] == ["staff_post", "reply"]
    assert _replies(events) == [uk.REVIEW_ACK]


@pytest.mark.asyncio
async def test_moderate_without_moderation_chat_never_claims_support() -> None:
    events: list[tuple] = []
    reports = _Reports(events, _review_case(moderation_chat_id=None))
    await _run_moderate(bot=_Bot(events), reports=reports, message=_Message(events))

    assert events == [("reply", uk.REVIEW_UNDELIVERED)]


@pytest.mark.asyncio
async def test_moderate_without_reply_only_prompts() -> None:
    events: list[tuple] = []
    reports = _Reports(events, _review_case())
    await _run_moderate(bot=_Bot(events), reports=reports, message=_Message(events, replied=False))

    assert events == [("reply", uk.MODERATE_NEED_REPLY)]


def test_review_undelivered_copy_is_honest_in_both_languages() -> None:
    assert uk.REVIEW_UNDELIVERED != uk.REVIEW_ACK
    assert "Support" in uk.REVIEW_UNDELIVERED
    assert "/moderate" in uk.REVIEW_UNDELIVERED
    assert en.REVIEW_UNDELIVERED != en.REVIEW_ACK
    assert "Support" in en.REVIEW_UNDELIVERED
    assert "/moderate" in en.REVIEW_UNDELIVERED
