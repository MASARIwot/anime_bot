from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from yuko.repositories.chats import PostgresChatRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.ops import PostgresOpsRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.ops import (
    OpsService,
    membership_events,
    safe_error_detail,
    telegram_deep_link,
)
from yuko.services.privacy import PrivacyService
from yuko.i18n import uk
from yuko.services.reports import ReportService
from yuko.settings import ConfigLoader
from yuko.services.moderation import JOIN_BURST_THRESHOLD, JoinBurstTracker
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers.membership import (
    on_chat_join_request,
    on_chat_member,
    on_my_chat_member,
    on_new_chat_members,
    reset_join_watch,
)
from yuko.telegram.middleware import IdentityMiddleware


class FakeTriage:
    def __init__(self) -> None:
        self.calls = 0
        self.seen: list[str] = []

    async def classify(self, *, text: str, reason: str, deps) -> dict:
        self.calls += 1
        self.seen.append(text)
        return {
            "verdict": "toxic",
            "severity": "medium",
            "summary": "образливе <b>слово</b>",
            "suggested_action": "add_to_blocklist",
            "keyword": "дурень<script>",
        }


def _reports(sessions, settings: ConfigLoader, triage: FakeTriage | None = None) -> tuple[ReportService, FakeTriage]:
    agent = triage or FakeTriage()
    service = ReportService(
        moderation=PostgresModerationRepository(sessions),
        users=PostgresUserRepository(sessions),
        chats=PostgresChatRepository(sessions),
        pending=PostgresPendingActionRepository(sessions),
        config=settings,
        triage=agent,
        privacy=PrivacyService(PostgresUserRepository(sessions)),
    )
    return service, agent


async def _token(sessions, action: str) -> str:
    pending = PostgresPendingActionRepository(sessions)
    # Pending rows are not listed by kind globally. Read them from the table through get after open.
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


async def _open(
    sessions,
    settings: ConfigLoader,
    *,
    opted_out: bool = False,
    admin: bool = True,
    can_delete: bool = True,
    message_date: datetime | None = None,
    excerpt: str = "ти дурень",
    reporter_name: str = "Оля",
    reported_name: str = "Ігор",
) -> tuple[ReportService, FakeTriage, object]:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", username="olya")
    await users.upsert(user_id=8, first_name="Ігор", username="ihor")
    if opted_out:
        await users.set_opt_out(8, True)
    chats = PostgresChatRepository(sessions)
    await chats.upsert(
        chat_id=-100,
        chat_type="supergroup",
        title="Кафе",
        bot_is_admin=admin,
        can_delete_messages=can_delete,
    )
    service, triage = _reports(sessions, settings)
    case = await service.open_case(
        chat_id=-100,
        thread_id=0,
        reporter_id=7,
        reporter_name=reporter_name,
        reported_user_id=8,
        reported_name=reported_name,
        reported_message_id=44,
        excerpt=excerpt,
        reason="образа",
        language="uk",
        has_reply=True,
        message_date=message_date or datetime.now(timezone.utc),
        chat_type="supergroup",
    )
    return service, triage, case


@pytest.mark.asyncio
async def test_report_requires_a_reply(sessions, settings) -> None:
    service, _triage = _reports(sessions, settings)
    case = await service.open_case(
        chat_id=-100,
        thread_id=0,
        reporter_id=7,
        reporter_name="Оля",
        reported_user_id=None,
        reported_name="",
        reported_message_id=None,
        excerpt="",
        reason="",
        language="uk",
        has_reply=False,
    )
    assert case.report_id is None
    assert "reply" in case.ack.lower() or "Відповідай" in case.ack
    assert case.staff_text is None


@pytest.mark.asyncio
async def test_report_escapes_html_and_offers_staff_buttons(sessions, settings) -> None:
    _service, triage, case = await _open(
        sessions,
        settings,
        excerpt="<b>ти дурень</b>",
        reporter_name="<i>Оля</i>",
        reported_name="<script>Ігор</script>",
    )
    assert case.report_id is not None
    assert triage.calls == 1
    assert case.staff_text is not None
    assert "<b>ти дурень</b>" not in case.staff_text
    assert "&lt;b&gt;ти дурень&lt;/b&gt;" in case.staff_text
    assert "&lt;i&gt;Оля&lt;/i&gt;" in case.staff_text
    assert "<script>" not in case.staff_text
    assert "&lt;script&gt;" in case.staff_text
    assert "дурень" in case.staff_text
    assert "dismiss" in case.buttons
    assert "warn" in case.buttons
    assert "block" in case.buttons
    assert "delete" in case.buttons
    assert case.moderation_chat_id == settings.moderation_chat_id
    assert case.forward is True
    assert case.has_staff_post
    assert case.reply_for(delivered=False) != case.ack
    stored = await PostgresModerationRepository(sessions).get_report(case.report_id)
    assert stored is not None
    assert stored.status == "open"
    assert stored.analysis is not None
    assert stored.analysis["keyword"] == "дурень<script>"


@pytest.mark.asyncio
async def test_opted_out_author_skips_triage_and_hides_history(sessions, settings) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=8, first_name="Ігор")
    messages = PostgresMessageRepository(sessions)
    await messages.add(
        chat_id=-100,
        thread_id=0,
        user_id=8,
        role="user",
        content="секретна історія розмови",
        telegram_message_id=12,
    )
    _service, triage, case = await _open(sessions, settings, opted_out=True, excerpt="лише це повідомлення")
    assert triage.calls == 0
    assert case.triage_called is False
    assert case.staff_text is not None
    assert "лише це повідомлення" in case.staff_text
    assert "секретна історія розмови" not in case.staff_text
    assert "block" not in case.buttons
    stored = await PostgresModerationRepository(sessions).get_report(case.report_id)
    assert stored is not None
    assert stored.reported_opted_out is True
    assert stored.analysis is None


@pytest.mark.asyncio
async def test_delete_button_requires_admin_delete_rights(sessions, settings) -> None:
    _service, _triage, case = await _open(sessions, settings, admin=False, can_delete=False)
    assert "delete" not in case.buttons
    _service, _triage, allowed = await _open(sessions, settings, admin=True, can_delete=True)
    assert "delete" in allowed.buttons


@pytest.mark.asyncio
async def test_delete_button_hidden_outside_delete_window(sessions, settings) -> None:
    old = datetime.now(timezone.utc) - timedelta(hours=49)
    _service, _triage, case = await _open(sessions, settings, message_date=old)
    assert "delete" not in case.buttons


async def _act(service: ReportService, sessions, action: str, *, actor_id: int, chat_id: int, name: str = "Мод"):
    token = await _token(sessions, action)
    deleted: list[tuple[int, int]] = []

    async def deleter(chat_id: int, message_id: int) -> bool:
        deleted.append((chat_id, message_id))
        return True

    outcome = await service.apply_staff_action(
        f"cb:{token}:{'dismiss' if action == 'dismiss' else action}",
        actor_id=actor_id,
        actor_name=name,
        chat_id=chat_id,
        language_code="uk",
        delete_message=deleter,
    )
    return outcome, deleted


@pytest.mark.asyncio
async def test_staff_actions_require_admin_in_moderation_chat(sessions, settings) -> None:
    service, _triage, case = await _open(sessions, settings)
    outcome, _deleted = await _act(service, sessions, "dismiss", actor_id=7, chat_id=settings.moderation_chat_id)
    assert outcome.changed is False
    assert "модератор" in outcome.toast.lower() or "moderator" in outcome.toast.lower()
    stored = await PostgresModerationRepository(sessions).get_report(case.report_id)
    assert stored is not None and stored.status == "open"

    outcome, _deleted = await _act(service, sessions, "dismiss", actor_id=1001, chat_id=-100)
    assert outcome.changed is False
    stored = await PostgresModerationRepository(sessions).get_report(case.report_id)
    assert stored is not None and stored.status == "open"


@pytest.mark.asyncio
async def test_dismiss_names_actor_and_rejects_second_tap(sessions, settings) -> None:
    service, _triage, case = await _open(sessions, settings)
    outcome, _deleted = await _act(
        service, sessions, "dismiss", actor_id=1001, chat_id=settings.moderation_chat_id, name="Саша"
    )
    assert outcome.changed is True
    assert outcome.edit is not None
    assert "Саша" in outcome.edit.text
    assert "1001" in outcome.edit.text
    assert outcome.edit.rows == ()
    stored = await PostgresModerationRepository(sessions).get_report(case.report_id)
    assert stored is not None
    assert stored.status == "dismissed"
    assert stored.resolved_by == 1001

    again, _deleted = await _act(service, sessions, "warn", actor_id=1002, chat_id=settings.moderation_chat_id)
    assert again.changed is False
    assert again.alert is True
    stored = await PostgresModerationRepository(sessions).get_report(case.report_id)
    assert stored is not None and stored.status == "dismissed"


@pytest.mark.asyncio
async def test_warn_is_recorded_for_that_chat(sessions, settings) -> None:
    service, _triage, case = await _open(sessions, settings)
    outcome, _deleted = await _act(service, sessions, "warn", actor_id=1001, chat_id=settings.moderation_chat_id)
    assert outcome.changed is True
    count = await PostgresModerationRepository(sessions).count_warns(-100, 8)
    assert count == 1
    other = await PostgresModerationRepository(sessions).count_warns(-200, 8)
    assert other == 0
    stored = await PostgresModerationRepository(sessions).get_report(case.report_id)
    assert stored is not None and stored.status == "warned"


@pytest.mark.asyncio
async def test_block_adds_suggested_keyword(sessions, settings) -> None:
    service, _triage, case = await _open(sessions, settings)
    outcome, _deleted = await _act(service, sessions, "block", actor_id=1001, chat_id=settings.moderation_chat_id)
    assert outcome.changed is True
    keywords = [item.keyword for item in await PostgresModerationRepository(sessions).list_keywords()]
    assert "дурень<script>" in keywords
    stored = await PostgresModerationRepository(sessions).get_report(case.report_id)
    assert stored is not None and stored.status == "blocked"


@pytest.mark.asyncio
async def test_delete_removes_reported_message_when_allowed(sessions, settings) -> None:
    service, _triage, case = await _open(sessions, settings)
    outcome, deleted = await _act(
        service, sessions, "delete", actor_id=1001, chat_id=settings.moderation_chat_id
    )
    assert outcome.changed is True
    assert deleted == [(-100, 44)]
    stored = await PostgresModerationRepository(sessions).get_report(case.report_id)
    assert stored is not None and stored.status == "deleted"


@pytest.mark.asyncio
async def test_failed_delete_leaves_the_case_open(sessions, settings) -> None:
    service, _triage, case = await _open(sessions, settings)
    token = await _token(sessions, "delete")

    async def deleter(chat_id: int, message_id: int) -> bool:
        return False

    outcome = await service.apply_staff_action(
        f"cb:{token}:delete",
        actor_id=1001,
        actor_name="Мод",
        chat_id=settings.moderation_chat_id,
        delete_message=deleter,
    )
    assert outcome.changed is False
    stored = await PostgresModerationRepository(sessions).get_report(case.report_id)
    assert stored is not None and stored.status == "open"


def test_membership_events_cover_lifecycle() -> None:
    assert membership_events(
        old_status="left",
        new_status="member",
        old_admin=False,
        new_admin=False,
        old_can_delete=False,
        new_can_delete=False,
    ) == ["added"]
    assert "promoted" in membership_events(
        old_status="member",
        new_status="administrator",
        old_admin=False,
        new_admin=True,
        old_can_delete=False,
        new_can_delete=True,
    )
    assert "demoted" in membership_events(
        old_status="administrator",
        new_status="member",
        old_admin=True,
        new_admin=False,
        old_can_delete=True,
        new_can_delete=False,
    )
    assert "lost_delete_rights" in membership_events(
        old_status="administrator",
        new_status="administrator",
        old_admin=True,
        new_admin=True,
        old_can_delete=True,
        new_can_delete=False,
    )
    assert membership_events(
        old_status="member",
        new_status="kicked",
        old_admin=False,
        new_admin=False,
        old_can_delete=False,
        new_can_delete=False,
    ) == ["kicked"]
    assert membership_events(
        old_status="administrator",
        new_status="left",
        old_admin=True,
        new_admin=False,
        old_can_delete=True,
        new_can_delete=False,
    ) == ["left", "lost_delete_rights"]


def test_telegram_deep_link_formats() -> None:
    assert telegram_deep_link(-1001234567890, 42) == "https://t.me/c/1234567890/42"
    assert telegram_deep_link(-1001234567890) == "https://t.me/c/1234567890"
    assert telegram_deep_link(-5530821534, 99) == "tg://openmessage?chat_id=-5530821534&message_id=99"
    assert telegram_deep_link(-5530821534) == "tg://openmessage?chat_id=-5530821534"


@pytest.mark.asyncio
async def test_alarms_name_the_chat_and_dedupe(sessions, settings) -> None:
    ops = OpsService(PostgresOpsRepository(sessions), settings, PostgresChatRepository(sessions))
    first = await ops.alarm(
        "added",
        chat_id=-1001234567890,
        title="Кафе <b>",
        chat_type="supergroup",
        message_id=17,
    )
    assert first is not None
    assert first.chat_id == settings.alarm_chat_id
    assert "-1001234567890" in first.text
    assert "Кафе &lt;b&gt;" in first.text
    assert "supergroup" in first.text
    assert "додано" in first.text
    assert "https://t.me/c/1234567890/17" in first.text
    assert "<code>17</code>" in first.text
    second = await ops.alarm(
        "added",
        chat_id=-1001234567890,
        title="Кафе <b>",
        chat_type="supergroup",
        message_id=18,
    )
    assert second is None
    other = await ops.alarm("left", chat_id=-1001234567890, title="Кафе", chat_type="supergroup")
    assert other is not None
    assert "https://t.me/c/1234567890" in other.text


@pytest.mark.asyncio
async def test_detected_only_for_left_or_kicked_chats(sessions, settings) -> None:
    ops = OpsService(PostgresOpsRepository(sessions), settings, PostgresChatRepository(sessions))
    # Cold / unknown chat: no alarm (human posting is not a bot-join incident).
    assert (
        await ops.detected(
            chat_id=-400,
            title="Новий",
            chat_type="supergroup",
            message_id=5,
            prior_status=None,
        )
        is None
    )
    assert (
        await ops.detected(
            chat_id=-400,
            title="Новий",
            chat_type="supergroup",
            prior_status="active",
        )
        is None
    )
    notice = await ops.detected(
        chat_id=-400,
        title="Новий",
        chat_type="supergroup",
        message_id=5,
        prior_status="left",
    )
    assert notice is not None
    assert "без події про вступ" in notice.text
    assert "tg://openmessage?chat_id=-400&amp;message_id=5" in notice.text
    assert await ops.detected(
        chat_id=-400,
        title="Новий",
        chat_type="supergroup",
        message_id=6,
        prior_status="left",
    ) is None
    assert await ops.detected(chat_id=55, title=None, chat_type="private", prior_status="left") is None
    assert (
        await ops.detected(
            chat_id=settings.moderation_chat_id,
            title="staff",
            chat_type="supergroup",
            prior_status="left",
        )
        is None
    )


@pytest.mark.asyncio
async def test_send_failure_marks_chat_left(sessions, settings) -> None:
    chats = PostgresChatRepository(sessions)
    await chats.upsert(chat_id=-500, chat_type="supergroup", title="Тихий")
    ops = OpsService(PostgresOpsRepository(sessions), settings, chats)
    assert await ops.note_send_failure(-500, "message is too long") is None
    notice = await ops.note_send_failure(-500, "Forbidden: bot was kicked from the supergroup chat")
    assert notice is not None
    assert notice.chat_id == settings.alarm_chat_id
    assert "-500" in notice.text
    chat = await chats.get(-500)
    assert chat is not None and chat.status == "left"


@pytest.mark.asyncio
async def test_maintenance_omits_secrets_and_is_rate_limited(sessions, settings) -> None:
    ops = OpsService(PostgresOpsRepository(sessions), settings)
    error = RuntimeError(
        "token 123456789:AAHsecretsecretsecretsecret12 key sk-live-secretvalue "
        "postgresql+asyncpg://yuko:secret@localhost/db prompt 'user said hello'"
    )
    notice = await ops.maintenance_error("handler_error", error)
    assert notice is not None
    assert notice.chat_id == settings.maintenance_chat_id
    assert "RuntimeError" in notice.text
    assert "sk-live-secretvalue" not in notice.text
    assert "AAHsecretsecretsecretsecret12" not in notice.text
    assert "secret@localhost" not in notice.text
    assert "user said hello" not in notice.text
    again = await ops.maintenance_error("handler_error", error)
    assert again is None
    detail = safe_error_detail(error)
    assert "sk-live-secretvalue" not in detail


@pytest.mark.asyncio
async def test_repeated_model_errors_post_maintenance(sessions, settings) -> None:
    ops = OpsService(PostgresOpsRepository(sessions), settings)
    error = RuntimeError("upstream failed")
    assert await ops.note_openai_error(error) is None
    assert await ops.note_openai_error(error) is None
    notice = await ops.note_openai_error(error)
    assert notice is not None
    assert notice.chat_id == settings.maintenance_chat_id
    assert "openai_error" in notice.text


@pytest.mark.asyncio
async def test_watch_pause_posts_maintenance(sessions, settings) -> None:
    ops = OpsService(PostgresOpsRepository(sessions), settings)
    notice = await ops.watch_paused(task_id=9, chat_id=-100, error_class="TimeoutError")
    assert notice is not None
    assert notice.chat_id == settings.maintenance_chat_id
    assert "watch_paused" in notice.text
    assert "TimeoutError" in notice.text


@pytest.mark.asyncio
async def test_membership_handler_posts_alarm(sessions, settings) -> None:
    from aiogram.types import Chat, ChatMemberLeft, ChatMemberMember, ChatMemberUpdated, User

    chats = PostgresChatRepository(sessions)
    ops = OpsService(PostgresOpsRepository(sessions), settings, chats)
    sent: list[tuple[int, str]] = []

    class RecordingBot:
        async def send_message(self, chat_id, text, **kwargs):
            sent.append((chat_id, text))
            return None

    event = ChatMemberUpdated(
        chat=Chat(id=-600, type="supergroup", title="Новий чат"),
        from_user=User(id=1, is_bot=False, first_name="Admin"),
        date=datetime(2026, 12, 11, 12, 0, 0),
        old_chat_member=ChatMemberLeft(user=User(id=99, is_bot=True, first_name="Yuko"), status="left"),
        new_chat_member=ChatMemberMember(user=User(id=99, is_bot=True, first_name="Yuko"), status="member"),
    )
    await on_my_chat_member(event, RecordingBot(), chats, ops)  # type: ignore[arg-type]
    assert sent
    assert sent[0][0] == settings.alarm_chat_id
    assert "-600" in sent[0][1]
    assert "Новий чат" in sent[0][1]
    stored = await chats.get(-600)
    assert stored is not None
    assert stored.status == "active"


@pytest.mark.asyncio
async def test_middleware_bootstraps_unknown_chat_without_alarm(sessions, settings) -> None:
    from aiogram.types import Chat, Message, User

    chats = PostgresChatRepository(sessions)
    users = PostgresUserRepository(sessions)
    ops = OpsService(PostgresOpsRepository(sessions), settings, chats)
    sent: list[tuple[int, str]] = []

    class RecordingBot:
        async def send_message(self, chat_id, text, **kwargs):
            sent.append((chat_id, text))
            return None

    middleware = IdentityMiddleware(chats, users, ops)
    message = Message(
        message_id=3,
        date=datetime(2026, 12, 11, 12, 0, 0),
        chat=Chat(id=-5530821534, type="group", title="Live Café"),
        from_user=User(id=7, is_bot=False, first_name="Оля"),
        text="https://www.etsy.com/listing/123",
    )

    async def handler(event, data):
        return "ok"

    result = await middleware(handler, message, {"bot": RecordingBot()})
    assert result == "ok"
    assert sent == []
    stored = await chats.get(-5530821534)
    assert stored is not None
    assert stored.status == "active"


@pytest.mark.asyncio
async def test_middleware_alarms_when_left_chat_receives_message(sessions, settings) -> None:
    from aiogram.types import Chat, Message, User

    chats = PostgresChatRepository(sessions)
    users = PostgresUserRepository(sessions)
    ops = OpsService(PostgresOpsRepository(sessions), settings, chats)
    await chats.upsert(chat_id=-700, chat_type="supergroup", title="Знайдений", status="left")
    sent: list[tuple[int, str]] = []

    class RecordingBot:
        async def send_message(self, chat_id, text, **kwargs):
            sent.append((chat_id, text))
            return None

    middleware = IdentityMiddleware(chats, users, ops)
    message = Message(
        message_id=3,
        date=datetime(2026, 12, 11, 12, 0, 0),
        chat=Chat(id=-700, type="supergroup", title="Знайдений"),
        from_user=User(id=7, is_bot=False, first_name="Оля"),
        text="привіт",
    )

    async def handler(event, data):
        return "ok"

    result = await middleware(handler, message, {"bot": RecordingBot()})
    assert result == "ok"
    assert sent
    assert sent[0][0] == settings.alarm_chat_id
    assert "-700" in sent[0][1]
    assert "<code>3</code>" in sent[0][1]
    assert "tg://openmessage?chat_id=-700&amp;message_id=3" in sent[0][1]
    revived = await chats.get(-700)
    assert revived is not None
    assert revived.status == "active"

    sent.clear()
    await middleware(handler, message, {"bot": RecordingBot()})
    assert sent == []


def test_join_burst_alerts_once_and_dedupes_same_user() -> None:
    tracker = JoinBurstTracker(threshold=3, window=timedelta(seconds=60), alert_cooldown=timedelta(minutes=10))
    now = datetime(2026, 12, 19, 15, 41, 0, tzinfo=timezone.utc)
    assert tracker.observe(-100, user_ids=(1,), now=now).should_alert is False
    assert tracker.observe(-100, user_ids=(1,), now=now + timedelta(seconds=1)).should_alert is False
    assert tracker.observe(-100, user_ids=(2,), now=now + timedelta(seconds=2)).should_alert is False
    hit = tracker.observe(-100, user_ids=(3,), now=now + timedelta(seconds=3))
    assert hit.should_alert is True
    assert hit.count == 3
    again = tracker.observe(-100, user_ids=(4,), now=now + timedelta(seconds=4))
    assert again.should_alert is False
    assert JOIN_BURST_THRESHOLD == 8


@pytest.mark.asyncio
async def test_foreign_bot_join_alarms_and_human_join_stays_quiet(sessions, settings) -> None:
    from aiogram.types import Chat, Message, User

    reset_join_watch()
    chats = PostgresChatRepository(sessions)
    ops = OpsService(PostgresOpsRepository(sessions), settings, chats)
    sent: list[tuple[int, str]] = []
    declined: list[tuple[int, int]] = []

    class RecordingBot:
        async def send_message(self, chat_id, text, **kwargs):
            sent.append((chat_id, text))
            return None

        async def decline_chat_join_request(self, chat_id, user_id):
            declined.append((chat_id, user_id))
            return True

    identity = BotIdentity(id=99, username="yuko_bot")
    human = Message(
        message_id=11,
        date=datetime(2026, 12, 19, 15, 41, 0),
        chat=Chat(id=-5530821534, type="supergroup", title="Кафе"),
        from_user=User(id=1, is_bot=False, first_name="Admin"),
        new_chat_members=[User(id=7, is_bot=False, first_name="Оля")],
    )
    await on_new_chat_members(human, RecordingBot(), ops, identity)  # type: ignore[arg-type]
    cafe = [item for item in sent if item[0] == -5530821534]
    alarm = [item for item in sent if item[0] == settings.alarm_chat_id]
    assert cafe and cafe[0][1] == uk.JOIN_GREETING.format(name="Оля")
    assert "Юко" in cafe[0][1]
    assert alarm == []
    sent.clear()

    bot_join = Message(
        message_id=12,
        date=datetime(2026, 12, 19, 15, 41, 5),
        chat=Chat(id=-5530821534, type="supergroup", title="Кафе"),
        from_user=User(id=1, is_bot=False, first_name="Admin"),
        new_chat_members=[User(id=555, is_bot=True, first_name="SpamBot", username="spam_bot")],
    )
    await on_new_chat_members(bot_join, RecordingBot(), ops, identity)  # type: ignore[arg-type]
    assert sent
    assert sent[0][0] == settings.alarm_chat_id
    assert "SpamBot" in sent[0][1]
    assert "іншого бота" in sent[0][1]


@pytest.mark.asyncio
async def test_bot_join_request_is_declined_and_alarmed(sessions, settings) -> None:
    from aiogram.types import Chat, ChatJoinRequest, User

    chats = PostgresChatRepository(sessions)
    ops = OpsService(PostgresOpsRepository(sessions), settings, chats)
    sent: list[tuple[int, str]] = []
    declined: list[tuple[int, int]] = []

    class RecordingBot:
        async def send_message(self, chat_id, text, **kwargs):
            sent.append((chat_id, text))
            return None

        async def decline_chat_join_request(self, chat_id, user_id):
            declined.append((chat_id, user_id))
            return True

    event = ChatJoinRequest(
        chat=Chat(id=-800, type="supergroup", title="Кафе"),
        from_user=User(id=777, is_bot=True, first_name="RaidBot"),
        user_chat_id=777,
        date=datetime(2026, 12, 19, 15, 42, 0),
    )
    await on_chat_join_request(event, RecordingBot(), ops, BotIdentity(id=99, username="yuko_bot"))  # type: ignore[arg-type]
    assert declined == [(-800, 777)]
    assert sent and sent[0][0] == settings.alarm_chat_id
    assert "RaidBot" in sent[0][1]

    sent.clear()
    declined.clear()
    human = ChatJoinRequest(
        chat=Chat(id=-800, type="supergroup", title="Кафе"),
        from_user=User(id=7, is_bot=False, first_name="Оля"),
        user_chat_id=7,
        date=datetime(2026, 12, 19, 15, 42, 1),
    )
    await on_chat_join_request(human, RecordingBot(), ops, BotIdentity(id=99, username="yuko_bot"))  # type: ignore[arg-type]
    assert sent == []
    assert declined == []


@pytest.mark.asyncio
async def test_chat_member_bot_join_alarms(sessions, settings) -> None:
    from aiogram.types import Chat, ChatMemberLeft, ChatMemberMember, ChatMemberUpdated, User

    chats = PostgresChatRepository(sessions)
    ops = OpsService(PostgresOpsRepository(sessions), settings, chats)
    sent: list[tuple[int, str]] = []

    class RecordingBot:
        async def send_message(self, chat_id, text, **kwargs):
            sent.append((chat_id, text))
            return None

    event = ChatMemberUpdated(
        chat=Chat(id=-801, type="supergroup", title="Кафе"),
        from_user=User(id=1, is_bot=False, first_name="Admin"),
        date=datetime(2026, 12, 19, 15, 43, 0),
        old_chat_member=ChatMemberLeft(user=User(id=888, is_bot=True, first_name="OtherBot"), status="left"),
        new_chat_member=ChatMemberMember(user=User(id=888, is_bot=True, first_name="OtherBot"), status="member"),
    )
    await on_chat_member(event, RecordingBot(), ops, BotIdentity(id=99, username="yuko_bot"))  # type: ignore[arg-type]
    assert sent and "OtherBot" in sent[0][1]
    assert sent[0][0] == settings.alarm_chat_id
