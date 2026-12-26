"""A group reply must not disclose a fact that still needs private Save / Skip."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.types import Chat, Message, User

from tests.yuko.fakes import FakeAnime, FakeIntent, FakeReply, ordinary_fact
from tests.yuko.helpers import build_turns, turn
from yuko.agents.translate import PassthroughTranslator
from yuko.domain.pending_memory import PendingMemoryReplyPolicy
from yuko.domain.turn import OutgoingMessage, RememberCandidate, ReplyDraft, TurnResult
from yuko.domain.view import ConfirmationPrompt, Screen
from yuko.i18n import en, uk
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.picker import AnimePickerService
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.telegram.presenters.send import send_turn_result

POLICY = PendingMemoryReplyPolicy()

UA_KEY = "паперовий дракончик"
UA_VALUE = "можливо, його звати Бузко"
UA_LEAK = (
    "Запам’ятала як непевну нотатку: можливо, твого паперового дракончика "
    "звати Бузко. Не фіксуватиму це як остаточне."
)
EN_KEY = "paper_dragon"
EN_VALUE = "maybe named Buzko"
EN_LEAK = "I remembered that your paper dragon is maybe named Buzko."
FRIEREN_HIT = {
    "mal_id": 52991,
    "title": "Sousou no Frieren",
    "score": 9.0,
    "status": "Finished",
    "synopsis": "An elf mage.",
    "url": "https://example.test/frieren",
    "image_url": "https://example.test/frieren.jpg",
    "trailer_url": None,
    "source": "anilist",
}


def test_group_pending_confirmation_always_uses_the_hold_line() -> None:
    for reply in (
        UA_LEAK,
        "Frieren — чудовий вибір.",
        "Твій пухнастик, мабуть, найкращий друг.",
        "Пам’ятатиму!",
        "Я люблю каву.",
        "Гаразд, хай поки полежить у чернетці.",
        "Frieren is a travelling mage. I'll ask before saving that.",
    ):
        fitted = POLICY.fit(
            reply,
            pending=True,
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        assert fitted == uk.MEMORY_PENDING_GROUP_REPLY
        assert "Бузко" not in fitted
        assert "Frieren" not in fitted
        assert "пухнастик" not in fitted
        assert "каву" not in fitted


def test_english_group_pending_confirmation_uses_the_hold_line() -> None:
    fitted = POLICY.fit(
        EN_LEAK,
        pending=True,
        chat_type="group",
        hold=en.MEMORY_PENDING_GROUP_REPLY,
    )
    assert fitted == en.MEMORY_PENDING_GROUP_REPLY
    assert "Buzko" not in fitted
    assert "remembered" not in fitted.casefold()


def test_group_reply_without_pending_confirmation_stays() -> None:
    reply = "Запам’ятала: твій улюблений тестовий напій — фіолетовий чай Лавандо."
    assert (
        POLICY.fit(
            reply,
            pending=False,
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == reply
    )


def test_direct_chat_keeps_the_model_reply() -> None:
    assert (
        POLICY.fit(
            UA_LEAK,
            pending=True,
            chat_type="private",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == UA_LEAK
    )


def test_group_pending_confirmation_public_hold_is_the_neutral_line() -> None:
    assert (
        POLICY.public_hold(
            pending=True,
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == uk.MEMORY_PENDING_GROUP_REPLY
    )
    assert (
        POLICY.public_hold(
            pending=True,
            chat_type="private",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        is None
    )
    assert (
        POLICY.public_hold(
            pending=False,
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        is None
    )


def _airing_picker(sessions) -> AnimePickerService:
    return AnimePickerService(
        PostgresPendingActionRepository(sessions),
        FakeAnime(),
        PassthroughTranslator(),
        PostgresMessageRepository(sessions),
    )


@pytest.mark.asyncio
async def test_group_uncertain_fact_does_not_leak_in_ukrainian_reply(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    draft = ReplyDraft(
        text=UA_LEAK,
        remember=(
            RememberCandidate(key=UA_KEY, value=UA_VALUE, sensitivity="uncertain"),
        ),
        language="uk",
    )
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=FakeReply(draft))
    result = await turns.handle(
        turn(text="Юко, запам'ятай, будь ласка: можливо, мій паперовий дракончик зветься Бузко.")
    )
    assert result.confirmations
    assert result.messages[0].text == uk.MEMORY_PENDING_GROUP_REPLY
    public = result.messages[0].text
    assert UA_KEY not in public
    assert "Бузко" not in public
    assert "Запам" not in public
    stored = await PostgresFactRepository(sessions).get(7, -100, UA_KEY)
    assert stored is not None and stored.confirmed is False
    history = await PostgresMessageRepository(sessions).recent_for_user(-100, 7)
    assistant = [row.content for row in history if row.role == "assistant"]
    assert assistant == [uk.MEMORY_PENDING_GROUP_REPLY]
    assert "pending_memory" in result.steps
    assert reply.calls == 1
    assert result.poster_title is None
    assert result.poster_url is None
    assert result.poster_caption is None
    assert result.sticker_mood is None


@pytest.mark.asyncio
async def test_group_paraphrase_and_unrelated_reply_become_the_hold_line(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    draft = ReplyDraft(
        text="Frieren — чудовий вибір. Я люблю каву.",
        remember=(
            RememberCandidate(
                key="улюблене аніме",
                value="можливо, Фрірен",
                sensitivity="uncertain",
            ),
        ),
        language="uk",
    )
    turns, _reply, _intent, _vibe = await build_turns(sessions, reply=FakeReply(draft))
    result = await turns.handle(
        turn(text="Юко, запам'ятай: можливо, моє улюблене аніме — Фрірен, але я ще не впевнений.")
    )
    assert result.confirmations
    assert result.messages[0].text == uk.MEMORY_PENDING_GROUP_REPLY
    assert "Frieren" not in result.messages[0].text
    assert "каву" not in result.messages[0].text


@pytest.mark.asyncio
async def test_group_poster_ask_without_pending_confirmation_still_attaches(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime(hits={"Frieren": FRIEREN_HIT, "Sousou no Frieren": FRIEREN_HIT})
    draft = ReplyDraft(
        text="Ось офіційний постер Frieren.",
        anime_image="Frieren",
        language="uk",
    )
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_search", query="Frieren"),
        reply=FakeReply(draft),
        anime=anime,
    )
    result = await turns.handle(turn(text="Юко, скинь фото Frieren"))
    assert result.confirmations == ()
    assert result.poster_url == "https://example.test/frieren.jpg"
    assert result.poster_title
    assert "Frieren" in (result.poster_title or "") or "Frieren" in (result.poster_caption or "")


@pytest.mark.asyncio
async def test_group_pending_confirmation_omits_the_poster_and_caption(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime(hits={"Frieren": FRIEREN_HIT, "Sousou no Frieren": FRIEREN_HIT})
    draft = ReplyDraft(
        text="Frieren — чудовий вибір.",
        anime_image="Frieren",
        sticker="celebrate",
        remember=(
            RememberCandidate(
                key="улюблене аніме",
                value="можливо, Фрірен",
                sensitivity="uncertain",
            ),
        ),
        language="uk",
    )
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_search", query="Frieren"),
        reply=FakeReply(draft),
        anime=anime,
    )
    result = await turns.handle(
        turn(
            text=(
                "Юко, запам'ятай: можливо, моє улюблене аніме — Frieren, "
                "але я ще не впевнений. Скинь фото Frieren."
            )
        )
    )
    assert result.confirmations
    assert result.messages[0].text == uk.MEMORY_PENDING_GROUP_REPLY
    assert result.poster_title is None
    assert result.poster_url is None
    assert result.poster_caption is None
    assert result.sticker_mood is None
    public = " ".join(
        part
        for part in (
            result.messages[0].text,
            result.poster_title,
            result.poster_caption,
            result.poster_url,
        )
        if part
    )
    assert "Frieren" not in public
    assert "Фрірен" not in public
    history = await PostgresMessageRepository(sessions).recent_for_user(-100, 7)
    assistant = [row.content for row in history if row.role == "assistant"]
    assert assistant == [uk.MEMORY_PENDING_GROUP_REPLY]


@pytest.mark.asyncio
async def test_group_mixed_question_still_uses_the_hold_line(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    draft = ReplyDraft(
        text="Зараз виходить тестове аніме «Паперовий ліхтарик». Колір запитаю окремо.",
        remember=(
            RememberCandidate(
                key="улюблений колір",
                value="можливо, фіолетовий",
                sensitivity="uncertain",
            ),
        ),
        language="uk",
    )
    turns, _reply, _intent, _vibe = await build_turns(sessions, reply=FakeReply(draft))
    result = await turns.handle(
        turn(
            text=(
                "Юко, запам'ятай: можливо, мій улюблений колір фіолетовий, "
                "але я ще не впевнений. І що зараз виходить?"
            )
        )
    )
    assert result.confirmations
    assert result.messages[0].text == uk.MEMORY_PENDING_GROUP_REPLY
    assert "фіолетов" not in result.messages[0].text
    assert "Паперовий ліхтарик" not in result.messages[0].text
    assert result.screen is None


@pytest.mark.asyncio
async def test_group_pending_confirmation_omits_the_airing_picker(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    draft = ReplyDraft(
        text="Зараз виходить Frieren. Колір запитаю окремо.",
        remember=(
            RememberCandidate(
                key="улюблений колір",
                value="можливо, фіолетовий",
                sensitivity="uncertain",
            ),
        ),
        language="uk",
    )
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_airing"),
        reply=FakeReply(draft),
        anime=FakeAnime(),
    )
    turns._picker = _airing_picker(sessions)
    result = await turns.handle(
        turn(
            text=(
                "Юко, запам'ятай: можливо, мій улюблений колір фіолетовий, "
                "але я ще не впевнений. І що зараз виходить?"
            )
        )
    )
    assert result.confirmations
    assert result.messages[0].text == uk.MEMORY_PENDING_GROUP_REPLY
    assert result.screen is None
    assert result.poster_title is None
    assert result.poster_url is None
    assert result.poster_caption is None
    assert result.sticker_mood is None
    history = await PostgresMessageRepository(sessions).recent_for_user(-100, 7)
    assistant = [row.content for row in history if row.role == "assistant"]
    assert assistant == [uk.MEMORY_PENDING_GROUP_REPLY]


@pytest.mark.asyncio
async def test_direct_chat_pending_confirmation_can_still_attach_the_airing_picker(
    sessions,
) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    draft = ReplyDraft(
        text="Зараз виходить Frieren. Запитаю, чи зберегти колір.",
        remember=(
            RememberCandidate(
                key="улюблений колір",
                value="можливо, фіолетовий",
                sensitivity="uncertain",
            ),
        ),
        language="uk",
    )
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_airing"),
        reply=FakeReply(draft),
        anime=FakeAnime(),
    )
    turns._picker = _airing_picker(sessions)
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text=(
                "запам'ятай: можливо, мій улюблений колір фіолетовий, "
                "але я ще не впевнений. І що зараз виходить?"
            ),
        )
    )
    assert result.confirmations
    assert "Frieren" in result.messages[0].text
    assert result.screen is not None
    assert result.screen.rows
    assert result.screen.rows[0][0].text == "Frieren"


@pytest.mark.asyncio
async def test_group_airing_ask_without_pending_confirmation_still_returns_the_picker(
    sessions,
) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_airing"),
        reply=FakeReply(ReplyDraft(text="Зараз виходить Frieren.", language="uk")),
        anime=FakeAnime(),
    )
    turns._picker = _airing_picker(sessions)
    result = await turns.handle(turn(text="Юко, що зараз виходить?"))
    assert result.confirmations == ()
    assert result.screen is not None
    assert result.screen.rows
    assert result.screen.rows[0][0].text == "Frieren"


@pytest.mark.asyncio
async def test_group_ordinary_fact_can_still_be_acknowledged_in_ukrainian(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    ack = "Запам’ятала: твій улюблений тестовий напій — фіолетовий чай Лавандо."
    draft = ReplyDraft(
        text=ack,
        remember=(ordinary_fact("улюблений напій", "фіолетовий чай Лавандо"),),
        language="uk",
    )
    turns, _reply, _intent, _vibe = await build_turns(sessions, reply=FakeReply(draft))
    result = await turns.handle(
        turn(text="Юко, запам'ятай назавжди: мій улюблений тестовий напій — фіолетовий чай Лавандо.")
    )
    assert result.confirmations == ()
    assert result.messages[0].text == ack
    stored = await PostgresFactRepository(sessions).get(7, -100, "улюблений напій")
    assert stored is not None and stored.confirmed is True


@pytest.mark.asyncio
async def test_later_hold_line_still_queues_the_next_confirmation(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    first = ReplyDraft(
        text=UA_LEAK,
        remember=(
            RememberCandidate(key=UA_KEY, value=UA_VALUE, sensitivity="uncertain"),
        ),
        language="uk",
    )
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=FakeReply(first))
    opened = await turns.handle(
        turn(text="Юко, запам'ятай, будь ласка: можливо, мій паперовий дракончик зветься Бузко.")
    )
    assert opened.messages[0].text == uk.MEMORY_PENDING_GROUP_REPLY
    reply.draft = ReplyDraft(
        text=uk.MEMORY_PENDING_GROUP_REPLY,
        remember=(
            RememberCandidate(
                key="улюблений колір",
                value="можливо, фіолетовий",
                sensitivity="uncertain",
            ),
        ),
        language="uk",
    )
    second = await turns.handle(
        turn(
            text="Юко, запам'ятай: можливо, мій улюблений колір фіолетовий, але я ще не впевнений.",
            telegram_message_id=11,
        )
    )
    assert second.confirmations
    assert second.messages[0].text == uk.MEMORY_PENDING_GROUP_REPLY
    assert "dedupe_reply" not in second.steps
    stored = await PostgresFactRepository(sessions).get(7, -100, "улюблений колір")
    assert stored is not None and stored.confirmed is False


@pytest.mark.asyncio
async def test_look_again_after_hold_does_not_restate_the_pending_fact(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    first = ReplyDraft(
        text=UA_LEAK,
        remember=(
            RememberCandidate(key=UA_KEY, value=UA_VALUE, sensitivity="uncertain"),
        ),
        language="uk",
    )
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=FakeReply(first))
    opened = await turns.handle(
        turn(text="Юко, запам'ятай, будь ласка: можливо, мій паперовий дракончик зветься Бузко.")
    )
    assert opened.messages[0].text == uk.MEMORY_PENDING_GROUP_REPLY
    reply.draft = ReplyDraft(text=UA_LEAK, language="uk")
    second = await turns.handle(
        turn(text="так подивися", telegram_message_id=11)
    )
    assert second.confirmations == ()
    assert second.messages[0].text == "Так, як уже казала щойно."
    assert "Бузко" not in second.messages[0].text
    assert UA_KEY not in second.messages[0].text
    assert "dedupe_reply" in second.steps


@pytest.mark.asyncio
async def test_look_again_with_ordinary_remember_does_not_restate_pending_fact(
    sessions,
) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    first = ReplyDraft(
        text=UA_LEAK,
        remember=(
            RememberCandidate(key=UA_KEY, value=UA_VALUE, sensitivity="uncertain"),
        ),
        language="uk",
    )
    turns, reply, _intent, _vibe = await build_turns(sessions, reply=FakeReply(first))
    opened = await turns.handle(
        turn(text="Юко, запам'ятай, будь ласка: можливо, мій паперовий дракончик зветься Бузко.")
    )
    assert opened.messages[0].text == uk.MEMORY_PENDING_GROUP_REPLY
    reply.draft = ReplyDraft(
        text=UA_LEAK,
        remember=(ordinary_fact("улюблений напій", "фіолетовий чай Лавандо"),),
        language="uk",
    )
    second = await turns.handle(turn(text="так подивися", telegram_message_id=11))
    assert second.confirmations == ()
    assert second.messages[0].text == "Так, як уже казала щойно."
    assert "Бузко" not in second.messages[0].text
    assert UA_KEY not in second.messages[0].text
    assert "dedupe_reply" in second.steps
    stored = await PostgresFactRepository(sessions).get(7, -100, "улюблений напій")
    assert stored is None


@pytest.mark.asyncio
async def test_ordinary_alright_still_collapses_on_look_again(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        reply=FakeReply(ReplyDraft(text=uk.MEMORY_PENDING_GROUP_REPLY, language="uk")),
    )
    first = await turns.handle(turn(text="Юко, дякую."))
    assert first.messages[0].text == uk.MEMORY_PENDING_GROUP_REPLY
    reply.draft = ReplyDraft(text="Кава вже на столі.", language="uk")
    second = await turns.handle(turn(text="так подивися", telegram_message_id=11))
    assert second.messages[0].text == "Так, як уже казала щойно."
    assert "dedupe_reply" in second.steps


@pytest.mark.asyncio
async def test_direct_chat_confirmation_keeps_the_ukrainian_reply(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    draft = ReplyDraft(
        text=UA_LEAK,
        remember=(
            RememberCandidate(key=UA_KEY, value=UA_VALUE, sensitivity="uncertain"),
        ),
        language="uk",
    )
    turns, _reply, _intent, _vibe = await build_turns(sessions, reply=FakeReply(draft))
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="запам'ятай, будь ласка: можливо, мій паперовий дракончик зветься Бузко.",
        )
    )
    assert result.confirmations
    assert result.messages[0].text == UA_LEAK
    assert "pending_memory" not in result.steps


@pytest.mark.asyncio
async def test_direct_chat_confirmation_can_still_attach_a_poster(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime(hits={"Frieren": FRIEREN_HIT, "Sousou no Frieren": FRIEREN_HIT})
    draft = ReplyDraft(
        text="Frieren — чудовий вибір. Запитаю, чи зберегти це.",
        anime_image="Frieren",
        remember=(
            RememberCandidate(
                key="улюблене аніме",
                value="можливо, Фрірен",
                sensitivity="uncertain",
            ),
        ),
        language="uk",
    )
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_search", query="Frieren"),
        reply=FakeReply(draft),
        anime=anime,
    )
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="запам'ятай: можливо, моє улюблене аніме — Frieren. Скинь фото Frieren.",
        )
    )
    assert result.confirmations
    assert "Frieren" in result.messages[0].text
    assert result.poster_url
    assert result.poster_title


class _Sink:
    def __init__(self, inner: Message) -> None:
        self._inner = inner
        self.replies: list[str] = []
        self.answers: list[str] = []
        self.photos: list[tuple[str, str | None]] = []
        self.chat = inner.chat
        self.bot = None
        self.is_topic_message = False
        self.message_thread_id = None

    def __getattr__(self, name: str):
        return getattr(self._inner, name)

    async def reply(self, text: str, **_kwargs):
        self.replies.append(text)
        return _message(message_id=42, text=text, chat=self.chat)

    async def answer(self, text: str, **_kwargs):
        self.answers.append(text)
        return _message(message_id=43, text=text, chat=self.chat)

    async def answer_photo(self, photo: str, caption: str | None = None, **_kwargs):
        self.photos.append((photo, caption))
        return _message(message_id=44, text=caption or "", chat=self.chat)


class _Bot:
    def __init__(self) -> None:
        self.dms: list[tuple[int, str]] = []
        self.group_sends: list[tuple[int, str]] = []
        self.stickers: list[str] = []

    async def send_message(self, chat_id: int, text: str, **kwargs):
        if kwargs.get("ephemeral_message_parameters") is not None:
            raise RuntimeError("ephemeral unavailable")
        if chat_id > 0:
            self.dms.append((chat_id, text))
            return _message(
                message_id=77,
                text=text,
                chat=Chat(id=chat_id, type="private", first_name="Оля"),
            )
        self.group_sends.append((chat_id, text))
        return _message(message_id=78, text=text, chat=Chat(id=chat_id, type="supergroup"))

    async def send_sticker(self, _chat_id: int, file_id: str, **_kwargs):
        self.stickers.append(file_id)
        raise RuntimeError("no sticker")

    async def send_chat_action(self, *_args, **_kwargs) -> bool:
        return True


class _Turns:
    async def record_sent_reply(self, **_kwargs) -> None:
        return None


def _message(**overrides) -> Message:
    payload = dict(
        message_id=10,
        date=datetime(2026, 12, 11, 12, 0, 0),
        chat=Chat(id=-100, type="supergroup", title="Café"),
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code="uk"),
        text="факт",
    )
    payload.update(overrides)
    return Message(**payload)


def _memory() -> MagicMock:
    memory = MagicMock()
    memory.confirmation_screen.return_value = Screen(
        text=f"Зберегти це?\n{UA_KEY}: {UA_VALUE}",
        html=True,
    )
    memory.group_confirmation_notice.return_value = Screen(
        text=uk.MEMORY_GROUP_NOTICE,
        html=False,
        deep_link_payload="memory",
        deep_link_label=uk.MEMORY_OPEN_DM,
    )
    memory.claim_group_confirmation_notice.return_value = True
    memory.release_group_confirmation_notice = MagicMock()
    memory.relocate_prompt = AsyncMock()
    memory.prompt_binding = AsyncMock(return_value=(-100, 0))
    memory.bind_prompt = AsyncMock()
    memory._pending = MagicMock()
    memory._pending.set_prompt_message_id = AsyncMock()
    return memory


@pytest.mark.asyncio
async def test_group_send_keeps_pending_fact_out_of_the_public_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sink = _Sink(_message())
    bot = _Bot()
    memory = _memory()
    prompt = ConfirmationPrompt(
        key=UA_KEY,
        value=UA_VALUE,
        language="uk",
        origin_chat_id=-100,
        save_action_id="save:1",
        skip_action_id="skip:1",
    )

    async def no_ephemeral(*_args, **_kwargs):
        return None

    monkeypatch.setattr("yuko.telegram.presenters.send.try_ephemeral", no_ephemeral)

    await send_turn_result(
        bot=bot,  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=TurnResult(
            kind="reply",
            messages=(OutgoingMessage(text=uk.MEMORY_PENDING_GROUP_REPLY),),
            chat_id=-100,
            user_id=7,
            language="uk",
            chat_type="supergroup",
            confirmations=(prompt,),
        ),
        catalog=StickerCatalog.load(),
        cooldown=StickerCooldown(),
        turns=_Turns(),  # type: ignore[arg-type]
        memory=memory,
        bot_username="yuko_bot",
    )

    public = " ".join(sink.replies + sink.answers + [text for _chat, text in bot.group_sends])
    assert uk.MEMORY_PENDING_GROUP_REPLY in sink.replies
    assert UA_KEY not in public
    assert "Бузко" not in public
    assert "Запам" not in public
    assert sink.photos == []
    assert bot.dms == [(7, f"Зберегти це?\n{UA_KEY}: {UA_VALUE}")]
    memory.group_confirmation_notice.assert_not_called()
