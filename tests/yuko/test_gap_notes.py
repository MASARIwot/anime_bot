from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import text

from tests.yuko.fakes import (
    FakeGenshinCatalog,
    FakeIntent,
    FakeReply,
    FakeSteam,
    FakeSteamNewsSource,
)
from tests.yuko.helpers import build_turns, turn
from yuko.domain.gap import (
    REPEAT_THRESHOLD,
    FeedbackNote,
    GapKind,
    draft_gap_note,
    looks_like_capability_ask,
)
from yuko.domain.turn import ReplyDraft
from yuko.integrations.franchise import CatalogRegistry
from yuko.repositories.gaps import PostgresGapRepository
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.ops import PostgresOpsRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.prompt_rules import PostgresPromptRuleRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.commands import CommandService
from yuko.services.gap_notes import GapNoteService
from yuko.services.privacy import PrivacyService
from yuko.services.steam_news import SteamNewsPickerService, SteamNewsTool
from yuko.settings import ConfigLoader

FEEDBACK_CHAT = -1005675905209


class _Capture:
    def __init__(self) -> None:
        self.notes: list[FeedbackNote] = []

    async def __call__(self, note: FeedbackNote) -> None:
        self.notes.append(note)


def _config(monkeypatch: pytest.MonkeyPatch) -> ConfigLoader:
    monkeypatch.setenv("FEEDBACK_CHAT_ID", str(FEEDBACK_CHAT))
    return ConfigLoader.from_environment(_env_file=None)


def _service(sessions, config: ConfigLoader, sender: _Capture | None = None) -> GapNoteService:
    service = GapNoteService(
        PostgresGapRepository(sessions),
        PostgresUserRepository(sessions),
        config,
        cooldown=timedelta(hours=24),
    )
    if sender is not None:
        service.set_sender(sender)
    return service


def test_capability_ask_ignores_a_single_joke() -> None:
    assert looks_like_capability_ask("Юко, додай мені крила як у янгола") is False
    assert looks_like_capability_ask("додай молока в каву") is False
    assert looks_like_capability_ask("більше матчі") is False
    assert looks_like_capability_ask("Юко, додай функцію голосових") is True
    assert looks_like_capability_ask("хочу щоб ти вміла кидати кубик") is True
    assert looks_like_capability_ask("please add support for dice") is True


def test_draft_note_is_short_ukrainian_without_private_fields() -> None:
    text = draft_gap_note(kind=GapKind.CATALOG_MISS, count=3)
    assert "Юко:" in text
    assert "промах каталогу" in text
    assert "Кількість: 3" in text
    assert text.count("\n") <= 2
    assert "277742269" not in text
    assert "user" not in text.lower()


@pytest.mark.asyncio
async def test_one_miss_does_not_post(sessions, settings: ConfigLoader, monkeypatch) -> None:
    config = _config(monkeypatch)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    sender = _Capture()
    notes = _service(sessions, config, sender)
    posted = await notes.record(GapKind.STEAM_MISS, user_id=7, chat_id=-100)
    assert posted is None
    assert sender.notes == []


@pytest.mark.asyncio
async def test_repeated_gap_posts_to_feedback_not_support(
    sessions, settings: ConfigLoader, monkeypatch
) -> None:
    config = _config(monkeypatch)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    sender = _Capture()
    notes = _service(sessions, config, sender)
    for _ in range(REPEAT_THRESHOLD - 1):
        assert await notes.record(GapKind.CATALOG_MISS, user_id=7, chat_id=-100) is None
    posted = await notes.record(GapKind.CATALOG_MISS, user_id=7, chat_id=-100)
    assert posted is not None
    assert posted.chat_id == FEEDBACK_CHAT
    assert posted.chat_id != config.moderation_chat_id
    assert posted.chat_id != config.maintenance_chat_id
    assert posted.count == REPEAT_THRESHOLD
    body = posted.text
    assert "промах каталогу" in body
    assert "Кількість: 3" in body
    assert "user_id" not in body
    assert "-100" not in body
    assert str(FEEDBACK_CHAT) not in body
    assert "Оля" not in body
    assert config.bot_token not in body
    assert len(sender.notes) == 1
    rules = PostgresPromptRuleRepository(sessions)
    assert await rules.list_active() == []


@pytest.mark.asyncio
async def test_opted_out_users_are_skipped(sessions, settings: ConfigLoader, monkeypatch) -> None:
    config = _config(monkeypatch)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    await users.set_opt_out(8, True)
    sender = _Capture()
    notes = _service(sessions, config, sender)
    for _ in range(REPEAT_THRESHOLD):
        assert await notes.record(GapKind.STEAM_MISS, user_id=8, chat_id=-100) is None
    await notes.record(GapKind.STEAM_MISS, user_id=7, chat_id=-100)
    await notes.record(GapKind.STEAM_MISS, user_id=7, chat_id=-100)
    posted = await notes.record(GapKind.STEAM_MISS, user_id=7, chat_id=-100)
    assert posted is not None
    assert posted.count == 3
    async with sessions() as session:
        opted = await session.scalar(text("SELECT COUNT(*) FROM gap_signals WHERE user_id = 8"))
        assert opted == 0


@pytest.mark.asyncio
async def test_later_opt_out_drops_that_person_from_the_count(
    sessions, settings: ConfigLoader, monkeypatch
) -> None:
    config = _config(monkeypatch)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    sender = _Capture()
    notes = _service(sessions, config, sender)
    await notes.record(GapKind.ENGLISH_ONLY_NEWS, user_id=7, chat_id=-100)
    await notes.record(GapKind.ENGLISH_ONLY_NEWS, user_id=8, chat_id=-100)
    await users.set_opt_out(8, True)
    posted = await notes.record(GapKind.ENGLISH_ONLY_NEWS, user_id=7, chat_id=-100)
    assert posted is None
    assert sender.notes == []


@pytest.mark.asyncio
async def test_same_gap_is_not_reposted_inside_the_cooldown(
    sessions, settings: ConfigLoader, monkeypatch
) -> None:
    config = _config(monkeypatch)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    sender = _Capture()
    notes = _service(sessions, config, sender)
    for _ in range(REPEAT_THRESHOLD):
        await notes.record(GapKind.CAPABILITY_ASK, user_id=7, chat_id=-100)
    assert len(sender.notes) == 1
    await notes.record(GapKind.CAPABILITY_ASK, user_id=7, chat_id=-100)
    await notes.record(GapKind.CAPABILITY_ASK, user_id=7, chat_id=-100)
    await notes.record(GapKind.CAPABILITY_ASK, user_id=7, chat_id=-100)
    assert len(sender.notes) == 1


@pytest.mark.asyncio
async def test_feedback_equal_to_moderation_is_not_used(
    sessions, settings: ConfigLoader, monkeypatch
) -> None:
    monkeypatch.setenv("FEEDBACK_CHAT_ID", str(settings.moderation_chat_id))
    config = ConfigLoader.from_environment(_env_file=None)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    sender = _Capture()
    notes = _service(sessions, config, sender)
    for _ in range(REPEAT_THRESHOLD):
        await notes.record(GapKind.CATALOG_MISS, user_id=7, chat_id=-100)
    assert sender.notes == []
    assert notes.destination_chat_id() is None


@pytest.mark.asyncio
async def test_idea_capability_ask_counts_but_plain_idea_does_not(
    sessions, settings: ConfigLoader, monkeypatch
) -> None:
    config = _config(monkeypatch)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    sender = _Capture()
    notes = _service(sessions, config, sender)
    commands = CommandService(
        users=users,
        privacy=PrivacyService(users),
        menu=PostgresMenuRepository(sessions),
        ops=PostgresOpsRepository(sessions),
        moderation=PostgresModerationRepository(sessions),
        config=config,
        gaps=notes,
    )
    await commands.idea(user_id=7, chat_id=-100, body="більше матчі", language="uk")
    await commands.idea(user_id=7, chat_id=-100, body="додай функцію кубика", language="uk")
    await commands.idea(user_id=7, chat_id=-100, body="хочу щоб ти вміла кидати кубик", language="uk")
    posted = await notes.record_capability_ask(
        "please add support for dice", user_id=7, chat_id=-100
    )
    assert posted is not None
    assert "запит на нову можливість" in posted.text
    assert "матчі" not in posted.text
    assert "кубик" not in posted.text


@pytest.mark.asyncio
async def test_catalog_miss_turn_records_the_gap(sessions, settings: ConfigLoader, monkeypatch) -> None:
    config = _config(monkeypatch)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    sender = _Capture()
    notes = _service(sessions, config, sender)
    catalog = FakeGenshinCatalog(miss=True)
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="game_search", query="Nobody"),
        reply=FakeReply(ReplyDraft(text="Не знайшла.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
        gaps=notes,
    )
    await turns.handle(turn(chat_type="private", chat_id=7, text="Yuko genshin who is Nobody?"))
    async with sessions() as session:
        count = await session.scalar(
            text("SELECT COUNT(*) FROM gap_signals WHERE kind = 'catalog_miss'")
        )
    assert count == 1
    assert sender.notes == []


@pytest.mark.asyncio
async def test_opted_out_turn_does_not_record(sessions, settings: ConfigLoader, monkeypatch) -> None:
    config = _config(monkeypatch)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.set_opt_out(7, True)
    notes = _service(sessions, config, _Capture())
    catalog = FakeGenshinCatalog(miss=True)
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="game_search", query="Nobody"),
        reply=FakeReply(ReplyDraft(text="Не знайшла.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
        gaps=notes,
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="Yuko genshin who is Nobody?"))
    assert result.kind == "silence"
    assert reply.calls == 0
    async with sessions() as session:
        count = await session.scalar(text("SELECT COUNT(*) FROM gap_signals"))
    assert count == 0


@pytest.mark.asyncio
async def test_steam_miss_and_english_only_news_are_recorded(
    sessions, settings: ConfigLoader, monkeypatch
) -> None:
    config = _config(monkeypatch)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    notes = _service(sessions, config, _Capture())
    steam = FakeSteam(miss=True)
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="steam_search", query="НевідомаГраXYZ123"),
        reply=FakeReply(ReplyDraft(text="Не знайшла.", language="uk")),
        steam=steam,
        catalogs=CatalogRegistry(()),
        gaps=notes,
    )
    await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, що за гра НевідомаГраXYZ123 у стімі?")
    )
    news = FakeSteamNewsSource(english_only=True)
    tool = SteamNewsTool(FakeSteam(), news)
    picker = SteamNewsPickerService(
        PostgresPendingActionRepository(sessions),
        tool,
        gaps=notes,
    )
    steam_turns, _r, _i, _v = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="ні", language="uk")),
        steam=FakeSteam(),
        steam_news=picker,
        steam_news_tool=tool,
        gaps=notes,
    )
    result = await steam_turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, новини Hades", telegram_message_id=12)
    )
    assert result.screen is not None
    async with sessions() as session:
        kinds = (
            await session.execute(text("SELECT kind FROM gap_signals ORDER BY id"))
        ).all()
    assert [row[0] for row in kinds] == ["steam_miss", "english_only_news"]


@pytest.mark.asyncio
async def test_english_news_ask_is_not_counted_as_ukrainian_gap(
    sessions, settings: ConfigLoader, monkeypatch
) -> None:
    config = _config(monkeypatch)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Olya")
    await users.set_preferred_language(7, "en")
    notes = _service(sessions, config, _Capture())
    news = FakeSteamNewsSource(english_only=True)
    tool = SteamNewsTool(FakeSteam(), news)
    picker = SteamNewsPickerService(
        PostgresPendingActionRepository(sessions),
        tool,
        gaps=notes,
    )
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="ok", language="en")),
        steam=FakeSteam(),
        steam_news=picker,
        steam_news_tool=tool,
        gaps=notes,
    )
    await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="Yuko, Hades news",
            language_code="en",
        )
    )
    async with sessions() as session:
        count = await session.scalar(text("SELECT COUNT(*) FROM gap_signals"))
    assert count == 0
