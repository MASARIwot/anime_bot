"""Catalog browse busy lock: double-tap → toast, single delivery."""

from __future__ import annotations

import asyncio

import pytest

from yuko.domain.catalog_browse import CatalogBrowseAsk
from yuko.domain.franchise import CatalogEntry
from yuko.i18n import catalog
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.callbacks import CallbackService, CatalogBusyRejected
from yuko.services.catalog_browse import CatalogBrowseService
from yuko.services.catalog_browse_busy import (
    CatalogBrowseBusyKey,
    CatalogBrowseBusyLock,
)
from yuko.services.catalog_browse_cache import CatalogBrowseCache
from yuko.services.memory import MemoryService
from yuko.services.privacy import PrivacyService
from tests.yuko.fakes import FakeSensitivity


class _FakeWarhammer:
    def __init__(self, entries: list[CatalogEntry], *, delay: float = 0.0) -> None:
        self.entries = entries
        self.delay = delay
        self.calls = 0

    async def list_primarchs(self) -> list[CatalogEntry]:
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        return list(self.entries)


class _FakeImages:
    async def image_url(self, name: str) -> str | None:
        return f"https://example.test/{name.replace(' ', '-')}.png"


class _Passthrough:
    async def translate(self, text: str, language: str = "uk") -> str:
        return text


def _entry(name: str, entity_id: str, *, image: str | None = None) -> CatalogEntry:
    return CatalogEntry(
        franchise_id="warhammer40k",
        kind="character",
        entity_id=entity_id,
        name=name,
        summary=f"{name} summary.",
        source_url=f"https://example.test/{entity_id}",
        image_url=image or f"https://example.test/{entity_id}.png",
        attributes={"Faction": "Space Marines"},
    )


def test_busy_lock_rejects_second_acquire() -> None:
    lock = CatalogBrowseBusyLock()
    key = CatalogBrowseBusyKey(chat_id=-1, thread_id=0, message_id=10)
    first = lock.hold(key)
    assert first is not None
    assert lock.hold(key) is None
    assert lock.is_busy(key)
    first.release()
    assert not lock.is_busy(key)
    again = lock.hold(key)
    assert again is not None
    again.release()


def test_busy_lock_isolates_chat_and_message() -> None:
    lock = CatalogBrowseBusyLock()
    a = CatalogBrowseBusyKey(chat_id=-1, thread_id=0, message_id=1)
    b = CatalogBrowseBusyKey(chat_id=-2, thread_id=0, message_id=1)
    c = CatalogBrowseBusyKey(chat_id=-1, thread_id=0, message_id=2)
    hold_a = lock.hold(a)
    assert hold_a is not None
    assert lock.hold(b) is not None
    assert lock.hold(c) is not None
    assert lock.hold(a) is None
    hold_a.release()


def test_busy_hold_context_releases() -> None:
    lock = CatalogBrowseBusyLock()
    key = CatalogBrowseBusyKey(chat_id=7, message_id=3)
    with lock.hold(key) as hold:
        assert hold is not None
        assert lock.is_busy(key)
    assert not lock.is_busy(key)


def test_stale_arrival_ticket_rejected_after_release() -> None:
    lock = CatalogBrowseBusyLock()
    key = CatalogBrowseBusyKey(chat_id=-1, thread_id=0, message_id=10)
    late = lock.arrive(key)
    first = lock.hold(key, lock.arrive(key))
    assert first is not None
    first.release()
    assert lock.hold(key, late) is None
    fresh = lock.arrive(key)
    again = lock.hold(key, fresh)
    assert again is not None
    again.release()


def test_ticket_from_other_key_does_not_acquire() -> None:
    lock = CatalogBrowseBusyLock()
    a = CatalogBrowseBusyKey(chat_id=-1, message_id=1)
    b = CatalogBrowseBusyKey(chat_id=-1, message_id=2)
    ticket_a = lock.arrive(a)
    assert lock.hold(b, ticket_a) is None
    assert not lock.is_busy(b)


@pytest.mark.asyncio
async def test_begin_catalog_rejects_double_tap(sessions) -> None:
    pending = PostgresPendingActionRepository(sessions)
    users = PostgresUserRepository(sessions)
    facts = PostgresFactRepository(sessions)
    busy = CatalogBrowseBusyLock()
    browse = CatalogBrowseService(
        pending,
        warhammer=_FakeWarhammer([_entry("Angron", "1")]),
        primarch_images=_FakeImages(),  # type: ignore[arg-type]
        translator=_Passthrough(),  # type: ignore[arg-type]
        cache=CatalogBrowseCache(),
    )
    callbacks = CallbackService(
        pending,
        MemoryService(facts, pending, FakeSensitivity()),
        PrivacyService(users),
        users,
        catalog_browse=browse,
        catalog_busy=busy,
    )
    screen = await browse.screen_for_ask(
        CatalogBrowseAsk(set_id="warhammer40k:primarchs"),
        language="uk",
        chat_id=-55,
    )
    assert screen is not None
    data = screen.rows[0][0].callback_data
    first = await callbacks.begin_catalog_callback(
        data, chat_id=-55, thread_id=0, message_id=100, actor_id=1
    )
    assert first is not None
    assert not isinstance(first, CatalogBusyRejected)
    second = await callbacks.begin_catalog_callback(
        data, chat_id=-55, thread_id=0, message_id=100, actor_id=1
    )
    assert isinstance(second, CatalogBusyRejected)
    assert second.toast == catalog("uk").CATALOG_BROWSE_WAIT
    first.release()
    third = await callbacks.begin_catalog_callback(
        data, chat_id=-55, thread_id=0, message_id=100, actor_id=1
    )
    assert third is not None
    assert not isinstance(third, CatalogBusyRejected)
    third.release()


@pytest.mark.asyncio
async def test_begin_catalog_ignores_non_catalog(sessions) -> None:
    pending = PostgresPendingActionRepository(sessions)
    users = PostgresUserRepository(sessions)
    facts = PostgresFactRepository(sessions)
    callbacks = CallbackService(
        pending,
        MemoryService(facts, pending, FakeSensitivity()),
        PrivacyService(users),
        users,
        catalog_busy=CatalogBrowseBusyLock(),
    )
    began = await callbacks.begin_catalog_callback(
        "cb:not-a-token:open", chat_id=-1, message_id=1, actor_id=1
    )
    assert began is None


@pytest.mark.asyncio
async def test_double_tap_single_photo_delivery(sessions) -> None:
    """Handler-shaped gate: two concurrent taps → one photo outcome delivered."""
    pending = PostgresPendingActionRepository(sessions)
    users = PostgresUserRepository(sessions)
    facts = PostgresFactRepository(sessions)
    busy = CatalogBrowseBusyLock()
    warhammer = _FakeWarhammer(
        [
            _entry("Angron", "1", image="https://example.test/a.png"),
            _entry("Fulgrim", "2", image="https://example.test/f.png"),
        ],
        delay=0.05,
    )
    browse = CatalogBrowseService(
        pending,
        warhammer=warhammer,
        primarch_images=_FakeImages(),  # type: ignore[arg-type]
        translator=_Passthrough(),  # type: ignore[arg-type]
        cache=CatalogBrowseCache(),
    )
    callbacks = CallbackService(
        pending,
        MemoryService(facts, pending, FakeSensitivity()),
        PrivacyService(users),
        users,
        catalog_browse=browse,
        catalog_busy=busy,
    )
    screen = await browse.screen_for_ask(
        CatalogBrowseAsk(set_id="warhammer40k:primarchs"),
        language="uk",
        chat_id=-77,
    )
    assert screen is not None
    data = screen.rows[0][0].callback_data
    delivered: list[str] = []
    toasts: list[str] = []

    attempted = 0
    both_attempted = asyncio.Event()

    async def _one_tap() -> None:
        nonlocal attempted
        began = await callbacks.begin_catalog_callback(
            data, chat_id=-77, thread_id=0, message_id=42, actor_id=9
        )
        attempted += 1
        if attempted == 2:
            both_attempted.set()
        if isinstance(began, CatalogBusyRejected):
            toasts.append(began.toast)
            return
        assert began is not None
        try:
            await both_attempted.wait()
            outcome = await callbacks.handle(data, actor_id=9, chat_id=-77)
            if outcome.photo_url:
                delivered.append(outcome.photo_url)
        finally:
            began.release()

    await asyncio.gather(_one_tap(), _one_tap())
    assert len(delivered) == 1
    assert delivered[0] == "https://example.test/a.png"
    assert toasts == [catalog("uk").CATALOG_BROWSE_WAIT]
    # After release, a later tap may deliver again.
    began = await callbacks.begin_catalog_callback(
        data, chat_id=-77, thread_id=0, message_id=42, actor_id=9
    )
    assert began is not None and not isinstance(began, CatalogBusyRejected)
    try:
        again = await callbacks.handle(data, actor_id=9, chat_id=-77)
        assert again.photo_url == "https://example.test/a.png"
    finally:
        began.release()


@pytest.mark.asyncio
async def test_next_button_double_tap_single_delivery(sessions) -> None:
    pending = PostgresPendingActionRepository(sessions)
    users = PostgresUserRepository(sessions)
    facts = PostgresFactRepository(sessions)
    busy = CatalogBrowseBusyLock()
    browse = CatalogBrowseService(
        pending,
        warhammer=_FakeWarhammer(
            [
                _entry("Angron", "1", image="https://example.test/a.png"),
                _entry("Fulgrim", "2", image="https://example.test/f.png"),
            ]
        ),
        primarch_images=_FakeImages(),  # type: ignore[arg-type]
        translator=_Passthrough(),  # type: ignore[arg-type]
        cache=CatalogBrowseCache(),
    )
    callbacks = CallbackService(
        pending,
        MemoryService(facts, pending, FakeSensitivity()),
        PrivacyService(users),
        users,
        catalog_browse=browse,
        catalog_busy=busy,
    )
    screen = await browse.screen_for_ask(
        CatalogBrowseAsk(set_id="warhammer40k:primarchs"),
        language="uk",
        chat_id=-88,
    )
    assert screen is not None
    picked = await callbacks.handle(screen.rows[0][0].callback_data, actor_id=1, chat_id=-88)
    assert picked.post is not None
    next_data = picked.post.rows[0][0].callback_data
    delivered: list[str] = []
    rejected = 0
    attempted = 0
    all_attempted = asyncio.Event()

    async def _tap_next() -> None:
        nonlocal rejected, attempted
        began = await callbacks.begin_catalog_callback(
            next_data, chat_id=-88, message_id=50, actor_id=1
        )
        attempted += 1
        if attempted == 3:
            all_attempted.set()
        if isinstance(began, CatalogBusyRejected):
            rejected += 1
            return
        assert began is not None
        try:
            await all_attempted.wait()
            outcome = await callbacks.handle(next_data, actor_id=1, chat_id=-88)
            if outcome.photo_url:
                delivered.append(outcome.photo_url)
        finally:
            began.release()

    await asyncio.gather(_tap_next(), _tap_next(), _tap_next())
    assert len(delivered) == 1
    assert delivered[0] == "https://example.test/f.png"
    assert rejected == 2


@pytest.mark.asyncio
async def test_late_begin_after_release_still_single_delivery(sessions) -> None:
    """A tap that starts in flight must not deliver after the first release."""
    pending = PostgresPendingActionRepository(sessions)
    users = PostgresUserRepository(sessions)
    facts = PostgresFactRepository(sessions)
    busy = CatalogBrowseBusyLock()
    browse = CatalogBrowseService(
        pending,
        warhammer=_FakeWarhammer(
            [
                _entry("Angron", "1", image="https://example.test/a.png"),
                _entry("Fulgrim", "2", image="https://example.test/f.png"),
            ]
        ),
        primarch_images=_FakeImages(),  # type: ignore[arg-type]
        translator=_Passthrough(),  # type: ignore[arg-type]
        cache=CatalogBrowseCache(),
    )
    callbacks = CallbackService(
        pending,
        MemoryService(facts, pending, FakeSensitivity()),
        PrivacyService(users),
        users,
        catalog_browse=browse,
        catalog_busy=busy,
    )
    screen = await browse.screen_for_ask(
        CatalogBrowseAsk(set_id="warhammer40k:primarchs"),
        language="uk",
        chat_id=-88,
    )
    assert screen is not None
    picked = await callbacks.handle(screen.rows[0][0].callback_data, actor_id=1, chat_id=-88)
    assert picked.post is not None
    next_data = picked.post.rows[0][0].callback_data
    delivered: list[str] = []
    rejected = 0
    started = 0
    first_released = asyncio.Event()
    orig_begin = callbacks.begin_catalog_callback

    async def _stall_later_begins(*args, **kwargs):
        nonlocal started
        started += 1
        if started > 1:
            await first_released.wait()
        return await orig_begin(*args, **kwargs)

    callbacks.begin_catalog_callback = _stall_later_begins  # type: ignore[method-assign]

    async def _tap_next() -> None:
        nonlocal rejected
        arrival = callbacks.note_callback_arrival(
            chat_id=-88, thread_id=0, message_id=50
        )
        began = await callbacks.begin_catalog_callback(
            next_data,
            chat_id=-88,
            message_id=50,
            actor_id=1,
            arrival=arrival,
        )
        if isinstance(began, CatalogBusyRejected):
            rejected += 1
            return
        assert began is not None
        try:
            outcome = await callbacks.handle(next_data, actor_id=1, chat_id=-88)
            if outcome.photo_url:
                delivered.append(outcome.photo_url)
        finally:
            began.release()
            first_released.set()

    await asyncio.gather(_tap_next(), _tap_next(), _tap_next())
    assert len(delivered) == 1
    assert delivered[0] == "https://example.test/f.png"
    assert rejected == 2


@pytest.mark.asyncio
async def test_catalog_callback_answers_before_slow_handle(sessions) -> None:
    """Café taps should clear the Telegram spinner before catalog I/O finishes."""
    from datetime import datetime

    from aiogram.types import CallbackQuery, Chat, Message, User

    from yuko.telegram.context import BotIdentity
    from yuko.telegram.handlers.callbacks import handle_callback

    pending = PostgresPendingActionRepository(sessions)
    users = PostgresUserRepository(sessions)
    facts = PostgresFactRepository(sessions)
    busy = CatalogBrowseBusyLock()
    warhammer = _FakeWarhammer(
        [_entry("Angron", "1", image="https://example.test/a.png")],
        delay=0.05,
    )
    browse = CatalogBrowseService(
        pending,
        warhammer=warhammer,
        primarch_images=_FakeImages(),  # type: ignore[arg-type]
        translator=_Passthrough(),  # type: ignore[arg-type]
        cache=CatalogBrowseCache(),
    )
    callbacks = CallbackService(
        pending,
        MemoryService(facts, pending, FakeSensitivity()),
        PrivacyService(users),
        users,
        catalog_browse=browse,
        catalog_busy=busy,
    )
    screen = await browse.screen_for_ask(
        CatalogBrowseAsk(set_id="warhammer40k:primarchs"),
        language="uk",
        chat_id=-55,
    )
    assert screen is not None
    data = screen.rows[0][0].callback_data
    events: list[str] = []

    class _Bot:
        async def __call__(self, method, request_timeout=None):
            name = type(method).__name__
            if name == "AnswerCallbackQuery":
                events.append("answer")
                return True
            if name == "SendChatAction":
                events.append("action")
                return True
            if name == "SendPhoto":
                events.append("photo")
                return Message(
                    message_id=90,
                    date=datetime(2026, 12, 22, 1, 0, 1),
                    chat=Chat(id=-55, type="supergroup", title="Кафе"),
                    photo=[],
                )
            if name in {"DeleteMessage", "EditMessageMedia", "EditMessageText", "SendMessage"}:
                return True
            return True

        async def send_chat_action(self, chat_id, action, **kwargs):
            events.append("action")
            return True

    class _RecordingCallbacks:
        def __init__(self, inner: CallbackService) -> None:
            self._inner = inner

        def note_callback_arrival(self, *args, **kwargs):
            return self._inner.note_callback_arrival(*args, **kwargs)

        async def begin_catalog_callback(self, *args, **kwargs):
            return await self._inner.begin_catalog_callback(*args, **kwargs)

        async def handle(self, *args, **kwargs):
            events.append("handle_start")
            outcome = await self._inner.handle(*args, **kwargs)
            events.append("handle_done")
            return outcome

    bot = _Bot()
    # Plain text menu message — delivery may send photo; we only assert answer-before-handle.
    message = Message(
        message_id=77,
        date=datetime(2026, 12, 22, 1, 0, 0),
        chat=Chat(id=-55, type="supergroup", title="Кафе"),
        from_user=User(id=9, is_bot=False, first_name="Оля", language_code="uk"),
        text="menu",
    ).as_(bot)
    query = CallbackQuery(
        id="cb-early",
        from_user=User(id=9, is_bot=False, first_name="Оля", language_code="uk"),
        chat_instance="cafe",
        message=message,
        data=data,
    ).as_(bot)

    await handle_callback(
        query,
        bot,  # type: ignore[arg-type]
        _RecordingCallbacks(callbacks),  # type: ignore[arg-type]
        BotIdentity(id=99, username="yuko_bot"),
    )
    assert "answer" in events
    assert "handle_start" in events
    assert events.index("answer") < events.index("handle_start")


@pytest.mark.asyncio
async def test_handler_late_tap_after_delivery_single_photo(sessions) -> None:
    """Production handler: a tap delayed before begin still cannot double-send."""
    from datetime import datetime

    from aiogram.types import CallbackQuery, Chat, Message, User

    from yuko.telegram.context import BotIdentity
    from yuko.telegram.handlers.callbacks import handle_callback

    pending = PostgresPendingActionRepository(sessions)
    users = PostgresUserRepository(sessions)
    facts = PostgresFactRepository(sessions)
    busy = CatalogBrowseBusyLock()
    browse = CatalogBrowseService(
        pending,
        warhammer=_FakeWarhammer(
            [
                _entry("Angron", "1", image="https://example.test/a.png"),
                _entry("Fulgrim", "2", image="https://example.test/f.png"),
            ]
        ),
        primarch_images=_FakeImages(),  # type: ignore[arg-type]
        translator=_Passthrough(),  # type: ignore[arg-type]
        cache=CatalogBrowseCache(),
    )
    callbacks = CallbackService(
        pending,
        MemoryService(facts, pending, FakeSensitivity()),
        PrivacyService(users),
        users,
        catalog_browse=browse,
        catalog_busy=busy,
    )
    screen = await browse.screen_for_ask(
        CatalogBrowseAsk(set_id="warhammer40k:primarchs"),
        language="uk",
        chat_id=-55,
    )
    assert screen is not None
    picked = await callbacks.handle(screen.rows[0][0].callback_data, actor_id=9, chat_id=-55)
    assert picked.post is not None
    next_data = picked.post.rows[0][0].callback_data
    photos: list[str] = []
    first_done = asyncio.Event()
    report_checks = 0

    class _Reports:
        async def is_report_action(self, data: str | None) -> bool:
            nonlocal report_checks
            report_checks += 1
            if report_checks > 1:
                await first_done.wait()
            return False

    class _Bot:
        async def __call__(self, method, request_timeout=None):
            name = type(method).__name__
            if name == "SendPhoto":
                photos.append(str(getattr(method, "photo", "")))
                return Message(
                    message_id=90 + len(photos),
                    date=datetime(2026, 12, 22, 1, 0, 1),
                    chat=Chat(id=-55, type="supergroup", title="Кафе"),
                    photo=[],
                )
            if name in {
                "AnswerCallbackQuery",
                "DeleteMessage",
                "EditMessageMedia",
                "EditMessageText",
                "SendMessage",
                "SendChatAction",
            }:
                if name == "EditMessageMedia":
                    photos.append("edit")
                return True
            return True

        async def send_chat_action(self, chat_id, action, **kwargs):
            return True

    bot = _Bot()
    message = Message(
        message_id=77,
        date=datetime(2026, 12, 22, 1, 0, 0),
        chat=Chat(id=-55, type="supergroup", title="Кафе"),
        from_user=User(id=9, is_bot=False, first_name="Оля", language_code="uk"),
        text="card",
    ).as_(bot)

    def _query(qid: str) -> CallbackQuery:
        return CallbackQuery(
            id=qid,
            from_user=User(id=9, is_bot=False, first_name="Оля", language_code="uk"),
            chat_instance="cafe",
            message=message,
            data=next_data,
        ).as_(bot)

    async def _tap(qid: str) -> None:
        await handle_callback(
            _query(qid),
            bot,  # type: ignore[arg-type]
            callbacks,
            BotIdentity(id=99, username="yuko_bot"),
            reports=_Reports(),  # type: ignore[arg-type]
        )
        first_done.set()

    await asyncio.gather(_tap("cb-1"), _tap("cb-2"), _tap("cb-3"))
    assert len(photos) == 1
