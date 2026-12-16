"""Flood and mention-tag → Support (MODERATION_CHAT_ID) Block/No (+ delete)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from tests.yuko.fakes import FakeReply
from tests.yuko.helpers import build_turns, turn
from yuko.domain.turn import Mention, ReplyDraft
from yuko.i18n import uk
from yuko.repositories.chats import PostgresChatRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.gate import is_moderation_tag_request
from yuko.services.moderation import FLOOD_THRESHOLD, FLOOD_WINDOW, FloodTracker
from yuko.services.ops import telegram_deep_link
from yuko.services.reports import ReportService
from yuko.settings import ConfigLoader


class FakeTriage:
    def __init__(self) -> None:
        self.calls = 0

    async def classify(self, *, text: str, reason: str, deps) -> dict:
        self.calls += 1
        return {
            "verdict": "toxic",
            "severity": "high",
            "summary": "образливе",
            "suggested_action": "warn",
            "keyword": "дурень",
        }


def _reports(sessions, settings: ConfigLoader, triage: FakeTriage | None = None) -> ReportService:
    return ReportService(
        moderation=PostgresModerationRepository(sessions),
        users=PostgresUserRepository(sessions),
        chats=PostgresChatRepository(sessions),
        pending=PostgresPendingActionRepository(sessions),
        config=settings,
        triage=triage or FakeTriage(),
    )


async def _token(sessions, action: str) -> str:
    async with sessions() as session:
        rows = (
            await session.execute(
                text("SELECT id, payload FROM pending_actions WHERE kind = 'report_action' ORDER BY created_at")
            )
        ).all()
    for row in rows:
        payload = row[1]
        if isinstance(payload, str):
            import json

            payload = json.loads(payload)
        if payload.get("action") == action:
            return str(row[0])
    raise AssertionError(f"no report action {action}")


def test_flood_tracker_alerts_once_per_cooldown() -> None:
    tracker = FloodTracker(threshold=3, window=timedelta(seconds=10), alert_cooldown=timedelta(minutes=5))
    now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
    assert tracker.observe(-100, 7, now=now).should_alert is False
    assert tracker.observe(-100, 7, now=now + timedelta(seconds=1)).should_alert is False
    hit = tracker.observe(-100, 7, now=now + timedelta(seconds=2))
    assert hit.should_alert is True
    assert hit.flooding is True
    assert hit.count == 3
    # Same burst still flooding, but alert already sent.
    again = tracker.observe(-100, 7, now=now + timedelta(seconds=3))
    assert again.should_alert is False
    assert again.flooding is True
    # After cooldown, a fresh burst can alert again.
    later = now + timedelta(minutes=6)
    for offset in range(3):
        hit = tracker.observe(-100, 7, now=later + timedelta(seconds=offset))
    assert hit.should_alert is True


def test_is_moderation_tag_request_requires_reply_to_other_user() -> None:
    assert (
        is_moderation_tag_request(
            turn(
                text="@yuko_bot",
                mentions=(Mention(username="yuko_bot"),),
                reply_to_message_id=44,
                reply_to_user_id=8,
            )
        )
        is True
    )
    assert (
        is_moderation_tag_request(
            turn(
                text="Юко, глянь",
                reply_to_message_id=44,
                reply_to_user_id=8,
            )
        )
        is True
    )
    # Photo / identity asks stay on vision — not Support — unless clearly a report.
    assert (
        is_moderation_tag_request(
            turn(
                text="Юко це ти",
                reply_to_message_id=44,
                reply_to_user_id=8,
                media_kind="photo",
                media_bytes=b"img",
                reply_text="[photo]",
            )
        )
        is False
    )
    assert (
        is_moderation_tag_request(
            turn(
                text="@yuko_bot глянь",
                mentions=(Mention(username="yuko_bot"),),
                reply_to_message_id=44,
                reply_to_user_id=8,
                reply_text="[photo] скрін",
            )
        )
        is False
    )
    assert (
        is_moderation_tag_request(
            turn(
                text="Юко це спам",
                reply_to_message_id=44,
                reply_to_user_id=8,
                media_kind="photo",
                media_bytes=b"img",
                reply_text="[photo]",
            )
        )
        is True
    )
    # Reply to the bot is ordinary conversation.
    assert (
        is_moderation_tag_request(
            turn(
                text="@yuko_bot привіт",
                mentions=(Mention(username="yuko_bot"),),
                reply_to_message_id=9,
                reply_to_user_id=99,
                bot_id=99,
            )
        )
        is False
    )
    # Mention without reply is not a Support review.
    assert is_moderation_tag_request(turn(text="@yuko_bot", mentions=(Mention(username="yuko_bot"),))) is False
    assert is_moderation_tag_request(turn(text="просто чат", chat_type="private")) is False


def test_flood_and_review_copy_is_ukrainian_first() -> None:
    assert "Заблокувати" in uk.FLOOD_BLOCK
    assert uk.FLOOD_NO == "Ні"
    assert "Support" in uk.REVIEW_ACK or "дивл" in uk.REVIEW_ACK.lower()
    assert "Флуд" in uk.FLOOD_STAFF
    assert "Перевірка" in uk.REVIEW_STAFF


def test_deep_link_for_support_quote() -> None:
    assert telegram_deep_link(-1001234567890, 55) == "https://t.me/c/1234567890/55"
    assert "openmessage" in telegram_deep_link(-5530821534, 12)


@pytest.mark.asyncio
async def test_flood_case_posts_block_no_delete_to_moderation_chat(sessions, settings) -> None:
    chats = PostgresChatRepository(sessions)
    await chats.upsert(chat_id=-100, chat_type="supergroup", title="Кафе", bot_is_admin=True, can_delete_messages=True)
    await PostgresUserRepository(sessions).upsert(user_id=7, first_name="Оля", username="olya")
    service = _reports(sessions, settings)
    case = await service.open_flood_case(
        chat_id=-100,
        thread_id=0,
        reported_user_id=7,
        reported_name="Оля",
        reported_message_id=88,
        excerpt="спам спам <b>спам</b>",
        message_count=FLOOD_THRESHOLD,
        message_date=datetime.now(timezone.utc),
        reported_username="olya",
        bot_user_id=99,
    )
    assert case.report_id is not None
    assert case.moderation_chat_id == settings.moderation_chat_id
    assert case.staff_text is not None
    assert "Флуд" in case.staff_text
    assert "&lt;b&gt;спам&lt;/b&gt;" in case.staff_text
    assert "t.me/c/" in case.staff_text or "openmessage" in case.staff_text
    assert "flood_block" in case.buttons
    assert "dismiss" in case.buttons
    assert "delete" in case.buttons
    assert "warn" not in case.buttons
    assert case.forward is True
    assert case.forward_message_id == 88
    labels = [button.text for row in (case.screen.rows if case.screen else ()) for button in row]
    assert uk.FLOOD_BLOCK in labels
    assert uk.FLOOD_NO in labels


@pytest.mark.asyncio
async def test_mention_review_runs_triage_and_support_buttons(sessions, settings) -> None:
    chats = PostgresChatRepository(sessions)
    await chats.upsert(chat_id=-100, chat_type="supergroup", title="Кафе", bot_is_admin=True, can_delete_messages=True)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Ігор", username="ihor")
    triage = FakeTriage()
    service = _reports(sessions, settings, triage)
    case = await service.open_mention_review_case(
        chat_id=-100,
        thread_id=0,
        reporter_id=7,
        reporter_name="Оля",
        reported_user_id=8,
        reported_name="Ігор",
        reported_message_id=44,
        excerpt="ти дурень",
        reason="глянь",
        language="uk",
        message_date=datetime.now(timezone.utc),
        reported_username="ihor",
    )
    assert triage.calls == 1
    assert case.triage_called is True
    assert case.ack == uk.REVIEW_ACK
    assert case.staff_text is not None
    assert "Перевірка" in case.staff_text
    assert "образливе" in case.staff_text
    assert "flood_block" in case.buttons
    assert "dismiss" in case.buttons
    assert "delete" in case.buttons
    assert case.moderation_chat_id == settings.moderation_chat_id


@pytest.mark.asyncio
async def test_flood_block_bans_and_does_not_seed_keyword(sessions, settings) -> None:
    chats = PostgresChatRepository(sessions)
    await chats.upsert(chat_id=-100, chat_type="supergroup", title="Кафе", bot_is_admin=True, can_delete_messages=True)
    await PostgresUserRepository(sessions).upsert(user_id=7, first_name="Оля", username="olya")
    service = _reports(sessions, settings)
    case = await service.open_flood_case(
        chat_id=-100,
        thread_id=0,
        reported_user_id=7,
        reported_name="Оля",
        reported_message_id=88,
        excerpt="spam",
        message_count=5,
        message_date=datetime.now(timezone.utc),
        reported_username="olya",
    )
    token = await _token(sessions, "flood_block")
    banned: list[tuple[int, int]] = []

    async def banner(chat_id: int, user_id: int) -> bool:
        banned.append((chat_id, user_id))
        return True

    outcome = await service.apply_staff_action(
        f"cb:{token}:block",
        actor_id=1001,
        actor_name="Саша",
        chat_id=settings.moderation_chat_id,
        ban_user=banner,
    )
    assert outcome.changed is True
    assert banned == [(-100, 7)]
    assert uk.FLOOD_BLOCKED in (outcome.edit.text if outcome.edit else "")
    keywords = [item.keyword for item in await PostgresModerationRepository(sessions).list_keywords()]
    assert "flood_ban" not in keywords
    assert "flood_warn" not in keywords
    warns = await PostgresModerationRepository(sessions).count_warns(-100, 7)
    assert warns == 1
    stored = await PostgresModerationRepository(sessions).get_report(case.report_id)
    assert stored is not None and stored.status == "blocked"


@pytest.mark.asyncio
async def test_flood_no_dismisses_without_ban(sessions, settings) -> None:
    chats = PostgresChatRepository(sessions)
    await chats.upsert(chat_id=-100, chat_type="supergroup", title="Кафе", bot_is_admin=True, can_delete_messages=True)
    service = _reports(sessions, settings)
    case = await service.open_flood_case(
        chat_id=-100,
        thread_id=0,
        reported_user_id=7,
        reported_name="Оля",
        reported_message_id=88,
        excerpt="spam",
        message_count=5,
        message_date=datetime.now(timezone.utc),
    )
    token = await _token(sessions, "dismiss")
    banned: list[tuple[int, int]] = []

    async def banner(chat_id: int, user_id: int) -> bool:
        banned.append((chat_id, user_id))
        return True

    outcome = await service.apply_staff_action(
        f"cb:{token}:dismiss",
        actor_id=1001,
        actor_name="Саша",
        chat_id=settings.moderation_chat_id,
        ban_user=banner,
    )
    assert outcome.changed is True
    assert banned == []
    stored = await PostgresModerationRepository(sessions).get_report(case.report_id)
    assert stored is not None and stored.status == "dismissed"


@pytest.mark.asyncio
async def test_turn_flood_opens_staff_case(sessions, settings) -> None:
    chats = PostgresChatRepository(sessions)
    await chats.upsert(chat_id=-100, chat_type="supergroup", title="Кафе", bot_is_admin=True, can_delete_messages=True)
    await PostgresUserRepository(sessions).upsert(user_id=7, first_name="Оля")
    reports = _reports(sessions, settings)
    flood = FloodTracker(threshold=3, window=FLOOD_WINDOW, alert_cooldown=timedelta(minutes=5))
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=FakeReply())
    turns._reports = reports
    turns._flood = flood
    # Warm the tracker below threshold.
    flood.observe(-100, 7)
    flood.observe(-100, 7)
    result = await turns.handle(turn(text="ще одне", user_id=7, chat_type="supergroup", telegram_message_id=50))
    assert result.kind == "flood_alert"
    assert result.staff_case is not None
    assert result.staff_case.moderation_chat_id == settings.moderation_chat_id
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_reply_moderate_opens_support_alert_with_block_no_delete(sessions, settings) -> None:
    """Reply /moderate reuses the #31 mention-review Support path (not /report keyboard)."""
    chats = PostgresChatRepository(sessions)
    await chats.upsert(chat_id=-100, chat_type="supergroup", title="Кафе", bot_is_admin=True, can_delete_messages=True)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Ігор", username="ihor")
    triage = FakeTriage()
    service = _reports(sessions, settings, triage)
    case = await service.open_mention_review_case(
        chat_id=-100,
        thread_id=0,
        reporter_id=7,
        reporter_name="Оля",
        reported_user_id=8,
        reported_name="Ігор",
        reported_message_id=44,
        excerpt="ти дурень <b>spam</b>",
        reason="образливо",
        language="uk",
        message_date=datetime.now(timezone.utc),
        reported_username="ihor",
    )
    assert triage.calls == 1
    assert case.report_id is not None
    assert case.moderation_chat_id == settings.moderation_chat_id
    assert case.ack == uk.REVIEW_ACK
    assert case.staff_text is not None
    assert "Перевірка" in case.staff_text
    assert "&lt;b&gt;spam&lt;/b&gt;" in case.staff_text
    assert "t.me/c/" in case.staff_text or "openmessage" in case.staff_text
    assert case.buttons == ("flood_block", "dismiss", "delete")
    assert "warn" not in case.buttons
    assert "block" not in case.buttons  # keyword block from /report, not Support Block
    labels = [button.text for row in (case.screen.rows if case.screen else ()) for button in row]
    assert uk.FLOOD_BLOCK in labels
    assert uk.FLOOD_NO in labels
    assert uk.REPORT_DELETE in labels
    assert case.forward is True
    assert case.forward_message_id == 44


def test_moderate_need_reply_copy_is_ukrainian_first() -> None:
    assert "/moderate" in uk.MODERATE_NEED_REPLY
    assert "Support" in uk.MODERATE_NEED_REPLY
    assert "/moderate" in uk.HELP_GROUP


def test_group_command_menu_includes_moderate() -> None:
    from yuko.telegram.command_scopes import group_commands

    assert "moderate" in {item.command for item in group_commands("uk")}
    assert "moderate" in {item.command for item in group_commands("en")}


@pytest.mark.asyncio
async def test_turn_mention_tag_opens_review_case(sessions, settings) -> None:
    chats = PostgresChatRepository(sessions)
    await chats.upsert(chat_id=-100, chat_type="supergroup", title="Кафе", bot_is_admin=True, can_delete_messages=True)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Ігор", username="ihor")
    triage = FakeTriage()
    reports = _reports(sessions, settings, triage)
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=FakeReply())
    turns._reports = reports
    result = await turns.handle(
        turn(
            text="@yuko_bot глянь",
            mentions=(Mention(username="yuko_bot"),),
            reply_to_message_id=44,
            reply_to_user_id=8,
            reply_to_display_name="Ігор",
            reply_to_username="ihor",
            reply_text="ти дурень",
            reply_message_date=datetime.now(timezone.utc),
        )
    )
    assert result.kind == "moderation_review"
    assert result.staff_case is not None
    assert result.messages and uk.REVIEW_ACK in result.messages[0].text
    assert triage.calls == 1
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_photo_identity_tag_uses_vision_not_support(sessions, settings) -> None:
    """Live TEST: «Юко це ти» on a photo must vision, not Support ack."""
    chats = PostgresChatRepository(sessions)
    await chats.upsert(chat_id=-100, chat_type="supergroup", title="Кафе", bot_is_admin=True, can_delete_messages=True)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Ігор", username="ihor")
    triage = FakeTriage()
    reports = _reports(sessions, settings, triage)
    turns, reply, intent, _vibe = await build_turns(
        sessions,
        reply=FakeReply(ReplyDraft(text="Хе, ні, це не я ☕", language="uk")),
    )
    turns._reports = reports
    result = await turns.handle(
        turn(
            text="Юко це ти",
            reply_to_message_id=44,
            reply_to_user_id=8,
            reply_to_display_name="Ігор",
            reply_to_username="ihor",
            reply_text="[photo]",
            reply_message_date=datetime.now(timezone.utc),
            media_kind="photo",
            media_bytes=b"face-bytes",
            media_bytes_list=(b"face-bytes",),
        )
    )
    assert result.kind == "reply"
    assert result.staff_case is None
    assert triage.calls == 0
    assert intent.calls == 0
    assert reply.calls == 1
    assert reply.last_images == (b"face-bytes",)
    assert "Analyze the image" in reply.last_user_text
