"""Maintenance-chat gate for operator /stats; public /docs and /capabilities in any chat."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from aiogram.filters import CommandObject
from aiogram.types import Chat, User

from yuko.i18n import en, uk
from yuko.services.language import reference_language
from yuko.services.operator_gate import MaintenanceOperatorGate
from yuko.settings import ConfigLoader
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers.admin import capabilities_command, docs_command, stats_command


def test_maintenance_gate_requires_admin_and_maintenance_chat(settings: ConfigLoader) -> None:
    gate = MaintenanceOperatorGate(settings)
    admin = settings.admin_ids[0]
    cafe_chat_id = -2004
    dm_chat_id = admin

    assert gate.allowed(user_id=admin, chat_id=settings.maintenance_chat_id)
    assert not gate.allowed(user_id=admin, chat_id=settings.moderation_chat_id)
    assert not gate.allowed(user_id=admin, chat_id=cafe_chat_id)
    assert not gate.allowed(user_id=admin, chat_id=dm_chat_id)
    assert not gate.allowed(user_id=999999, chat_id=settings.maintenance_chat_id)


class _ReplyMessage:
    def __init__(
        self,
        *,
        user_id: int,
        chat_id: int,
        text: str,
        chat_type: str = "supergroup",
        language_code: str = "uk",
    ) -> None:
        self.from_user = User(
            id=user_id, is_bot=False, first_name="Адмін", language_code=language_code
        )
        self.chat = Chat(id=chat_id, type=chat_type, title="Staff")
        self.text = text
        self.replies: list[str] = []

    async def reply(self, text: str, **_kwargs) -> None:
        self.replies.append(text)


class _Commands:
    """Turn language plus the saved ``/language`` choice the reference pages read."""

    def __init__(self, language: str = "uk", *, saved: str | None = None) -> None:
        self.language = language
        self.saved = saved

    async def language_for(self, *_args, **_kwargs) -> str:
        return self.language

    async def reference_language(self, _user_id: int, requested: str | None = None) -> str:
        return reference_language(preferred=self.saved, requested=requested)


class _Stats:
    def __init__(self, gate: MaintenanceOperatorGate) -> None:
        self._gate = gate
        self.rendered = 0

    def allowed(self, *, user_id: int, chat_id: int) -> bool:
        return self._gate.allowed(user_id=user_id, chat_id=chat_id)

    async def render(self, *, language: str = "uk") -> str:
        self.rendered += 1
        self.language = language
        return "<b>Yuko /stats</b>"


class _Docs:
    def __init__(self, *, fail: bool = False) -> None:
        self.published = 0
        self.doc_ids: list[str] = []
        self.languages: list[str | None] = []
        self.fail = fail

    async def publish(self, doc_id: str = "architecture", language: str | None = None):
        self.published += 1
        self.doc_ids.append(doc_id)
        self.languages.append(language)
        if self.fail:
            raise RuntimeError("telegraph down")
        if doc_id == "capabilities":
            page = "Yuko-capabilities-en" if language == "en" else "Yuko-capabilities"
            return SimpleNamespace(url=f"https://telegra.ph/{page}")
        return SimpleNamespace(url="https://telegra.ph/Yuko-architecture")


def _command(args: str | None = None) -> CommandObject:
    return CommandObject(prefix="/", command="capabilities", args=args)


@pytest.mark.asyncio
async def test_stats_replies_only_in_maintenance(settings: ConfigLoader) -> None:
    gate = MaintenanceOperatorGate(settings)
    bot = BotIdentity(id=99, username="mvsyukobot")
    admin = settings.admin_ids[0]
    cafe_chat_id = -2004

    cases = (
        (settings.maintenance_chat_id, True),
        (settings.moderation_chat_id, False),
        (cafe_chat_id, False),
    )
    for chat_id, expect_reply in cases:
        stats = _Stats(gate)
        stats_message = _ReplyMessage(user_id=admin, chat_id=chat_id, text="/stats")

        await stats_command(stats_message, bot, stats)  # type: ignore[arg-type]

        if expect_reply:
            assert stats_message.replies == ["<b>Yuko /stats</b>"]
            assert stats.rendered == 1
        else:
            assert stats_message.replies == []
            assert stats.rendered == 0


@pytest.mark.asyncio
async def test_docs_replies_in_any_chat(settings: ConfigLoader) -> None:
    bot = BotIdentity(id=99, username="mvsyukobot")
    stranger = 999999
    chats = (
        (settings.maintenance_chat_id, "supergroup"),
        (settings.moderation_chat_id, "supergroup"),
        (-2004, "supergroup"),
        (stranger, "private"),
    )
    for chat_id, chat_type in chats:
        docs = _Docs()
        docs_message = _ReplyMessage(
            user_id=stranger, chat_id=chat_id, text="/docs", chat_type=chat_type
        )
        await docs_command(docs_message, bot, docs, _Commands())  # type: ignore[arg-type]
        assert docs_message.replies == ["https://telegra.ph/Yuko-architecture"]
        assert docs.published == 1
        assert docs.doc_ids == ["architecture"]


@pytest.mark.asyncio
async def test_capabilities_replies_in_any_chat(settings: ConfigLoader) -> None:
    bot = BotIdentity(id=99, username="mvsyukobot")
    stranger = 999999
    chats = (
        (settings.maintenance_chat_id, "supergroup"),
        (settings.moderation_chat_id, "supergroup"),
        (-2004, "supergroup"),
        (stranger, "private"),
    )
    for chat_id, chat_type in chats:
        docs = _Docs()
        caps_message = _ReplyMessage(
            user_id=stranger, chat_id=chat_id, text="/capabilities", chat_type=chat_type
        )
        await capabilities_command(caps_message, bot, docs, _Commands())  # type: ignore[arg-type]
        assert caps_message.replies == ["https://telegra.ph/Yuko-capabilities"]
        assert docs.published == 1
        assert docs.doc_ids == ["capabilities"]
        assert docs.languages == ["uk"]


@pytest.mark.asyncio
async def test_stats_stays_silent_for_non_admin_in_maintenance(
    settings: ConfigLoader,
) -> None:
    gate = MaintenanceOperatorGate(settings)
    bot = BotIdentity(id=99, username="mvsyukobot")
    stats = _Stats(gate)
    stats_message = _ReplyMessage(
        user_id=999999,
        chat_id=settings.maintenance_chat_id,
        text="/stats@mvsyukobot",
    )

    await stats_command(stats_message, bot, stats)  # type: ignore[arg-type]

    assert stats_message.replies == []
    assert stats.rendered == 0


@pytest.mark.asyncio
async def test_stats_and_docs_accept_live_bot_mention(settings: ConfigLoader) -> None:
    gate = MaintenanceOperatorGate(settings)
    bot = BotIdentity(id=99, username="mvsyukobot")
    admin = settings.admin_ids[0]
    stats = _Stats(gate)
    docs = _Docs()
    stats_message = _ReplyMessage(
        user_id=admin,
        chat_id=settings.maintenance_chat_id,
        text="/stats@mvsyukobot",
    )
    docs_message = _ReplyMessage(
        user_id=admin,
        chat_id=settings.maintenance_chat_id,
        text="/docs@MVSYukoBot",
    )

    await stats_command(stats_message, bot, stats)  # type: ignore[arg-type]
    await docs_command(docs_message, bot, docs, _Commands())  # type: ignore[arg-type]

    assert stats_message.replies == ["<b>Yuko /stats</b>"]
    assert docs_message.replies == ["https://telegra.ph/Yuko-architecture"]


@pytest.mark.asyncio
async def test_stats_aimed_at_former_username_hints_maintenance_admin(
    settings: ConfigLoader,
) -> None:
    """Live process is @mvsyukobot; Maintenance admin gets a short hint, not silence."""
    gate = MaintenanceOperatorGate(settings)
    bot = BotIdentity(id=99, username="mvsyukobot")
    admin = settings.admin_ids[0]
    stats = _Stats(gate)
    stats_message = _ReplyMessage(
        user_id=admin,
        chat_id=settings.maintenance_chat_id,
        text="/stats@melvoice_bot",
    )

    await stats_command(stats_message, bot, stats)  # type: ignore[arg-type]

    assert stats_message.replies == [uk.STATS_WRONG_BOT.format(username="mvsyukobot")]
    assert stats.rendered == 0


@pytest.mark.asyncio
async def test_docs_aimed_at_former_username_stays_silent(settings: ConfigLoader) -> None:
    bot = BotIdentity(id=99, username="mvsyukobot")
    admin = settings.admin_ids[0]
    docs = _Docs()
    docs_message = _ReplyMessage(
        user_id=admin,
        chat_id=settings.maintenance_chat_id,
        text="/docs@melvoice_bot",
    )

    await docs_command(docs_message, bot, docs, _Commands())  # type: ignore[arg-type]

    assert docs_message.replies == []
    assert docs.published == 0


@pytest.mark.asyncio
async def test_capabilities_aimed_at_former_username_stays_silent(
    settings: ConfigLoader,
) -> None:
    bot = BotIdentity(id=99, username="mvsyukobot")
    docs = _Docs()
    caps_message = _ReplyMessage(
        user_id=settings.admin_ids[0],
        chat_id=settings.maintenance_chat_id,
        text="/capabilities@melvoice_bot",
    )

    await capabilities_command(caps_message, bot, docs, _Commands())  # type: ignore[arg-type]

    assert caps_message.replies == []
    assert docs.published == 0


@pytest.mark.asyncio
async def test_stats_wrong_bot_mention_stays_silent_outside_gate(
    settings: ConfigLoader,
) -> None:
    gate = MaintenanceOperatorGate(settings)
    bot = BotIdentity(id=99, username="mvsyukobot")
    stats = _Stats(gate)
    stranger = _ReplyMessage(
        user_id=999999,
        chat_id=settings.maintenance_chat_id,
        text="/stats@melvoice_bot",
    )
    cafe_admin = _ReplyMessage(
        user_id=settings.admin_ids[0],
        chat_id=-2004,
        text="/stats@melvoice_bot",
    )

    await stats_command(stranger, bot, stats)  # type: ignore[arg-type]
    await stats_command(cafe_admin, bot, stats)  # type: ignore[arg-type]

    assert stranger.replies == []
    assert cafe_admin.replies == []
    assert stats.rendered == 0


@pytest.mark.asyncio
async def test_docs_publish_failure_uses_uk_and_en() -> None:
    bot = BotIdentity(id=99, username="mvsyukobot")
    uk_message = _ReplyMessage(user_id=7, chat_id=-2004, text="/docs", language_code="uk")
    en_message = _ReplyMessage(user_id=7, chat_id=-2004, text="/docs", language_code="en")

    await docs_command(uk_message, bot, _Docs(fail=True), _Commands("uk"))  # type: ignore[arg-type]
    await docs_command(en_message, bot, _Docs(fail=True), _Commands("en"))  # type: ignore[arg-type]

    assert uk_message.replies == [uk.DOCS_PUBLISH_FAILED]
    assert en_message.replies == [en.DOCS_PUBLISH_FAILED]


@pytest.mark.asyncio
async def test_capabilities_publish_failure_uses_uk_and_en() -> None:
    bot = BotIdentity(id=99, username="mvsyukobot")
    uk_message = _ReplyMessage(
        user_id=7, chat_id=-2004, text="/capabilities", language_code="uk"
    )
    en_message = _ReplyMessage(
        user_id=7, chat_id=-2004, text="/capabilities", language_code="en"
    )

    await capabilities_command(uk_message, bot, _Docs(fail=True), _Commands("uk"))  # type: ignore[arg-type]
    await capabilities_command(
        en_message, bot, _Docs(fail=True), _Commands("en", saved="en")  # type: ignore[arg-type]
    )

    assert uk_message.replies == [uk.DOCS_PUBLISH_FAILED]
    assert en_message.replies == [en.DOCS_PUBLISH_FAILED]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("chat_type", "language_code"),
    [("supergroup", "uk"), ("supergroup", "en"), ("private", "en"), ("private", None)],
)
async def test_capabilities_defaults_to_ukrainian_page(
    chat_type: str, language_code: str | None
) -> None:
    """Telegram's app language alone is not a clear English choice (issue #132)."""
    bot = BotIdentity(id=99, username="mvsyukobot")
    docs = _Docs()
    message = _ReplyMessage(
        user_id=7, chat_id=-2004, text="/capabilities", chat_type=chat_type,
        language_code=language_code or "",
    )

    await capabilities_command(message, bot, docs, _Commands("en"), _command())  # type: ignore[arg-type]

    assert docs.languages == ["uk"]
    assert message.replies == ["https://telegra.ph/Yuko-capabilities"]


@pytest.mark.asyncio
@pytest.mark.parametrize("chat_type", ["supergroup", "private"])
async def test_capabilities_after_language_en_opens_english_page(chat_type: str) -> None:
    bot = BotIdentity(id=99, username="mvsyukobot")
    docs = _Docs()
    message = _ReplyMessage(user_id=7, chat_id=-2004, text="/capabilities", chat_type=chat_type)

    await capabilities_command(message, bot, docs, _Commands("uk", saved="en"), _command())  # type: ignore[arg-type]

    assert docs.languages == ["en"]
    assert message.replies == ["https://telegra.ph/Yuko-capabilities-en"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("args", "saved", "expected"),
    [("en", None, "en"), ("EN", "uk", "en"), ("uk", "en", "uk"), ("щось", "en", "en"), ("щось", None, "uk")],
)
async def test_capabilities_argument_picks_the_page(
    args: str, saved: str | None, expected: str
) -> None:
    bot = BotIdentity(id=99, username="mvsyukobot")
    docs = _Docs()
    message = _ReplyMessage(user_id=7, chat_id=-2004, text=f"/capabilities {args}")

    await capabilities_command(message, bot, docs, _Commands("uk", saved=saved), _command(args))  # type: ignore[arg-type]

    assert docs.languages == [expected]
