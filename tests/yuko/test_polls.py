"""Context poll drafts, corrections, confirm, cancel, and missing asks."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from tests.yuko.fakes import FakePollClient, FakePollDrafter
from tests.yuko.helpers import build_turns, turn
from yuko.domain.poll import PollDraft
from yuko.domain.poll_topic import (
    draft_matches_ask,
    named_poll_draft,
    named_poll_topic,
    poll_ask_uses_recent_chat,
)
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.callbacks import CallbackService, parse_callback
from yuko.services.memory import MemoryService
from yuko.services.polls import (
    SEND_COOLDOWN,
    PollService,
    PollSpamGuard,
    looks_like_poll_ask,
    parse_exact_poll,
    poll_ask_key,
    poll_draft_key,
)
from yuko.services.privacy import PrivacyService


def test_looks_like_poll_ask_and_exact_parse() -> None:
    assert looks_like_poll_ask("Юко, зроби опитування")
    assert looks_like_poll_ask("зроби опитування: Що дивимось?")
    assert looks_like_poll_ask("проголосуємо, що дивимось")
    assert not looks_like_poll_ask("опитування було цікаве")
    assert not looks_like_poll_ask("Юко, привіт")
    assert looks_like_poll_ask("Зроби опитування хто з них краще")
    assert looks_like_poll_ask("Зроби меню , з кнопочками і текстом , і фото")
    assert not looks_like_poll_ask("меню")
    assert not looks_like_poll_ask("меню кав'ярні")
    assert not looks_like_poll_ask("Зроби меню карток таро")
    exact = parse_exact_poll(
        "Юко, зроби опитування:\nЩо дивимось сьогодні?\n1. Frieren\n2. Аптекарка\n3. Dungeon Meshi"
    )
    assert exact is not None
    assert exact.question == "Що дивимось сьогодні?"
    assert exact.options == ("Frieren", "Аптекарка", "Dungeon Meshi")
    labeled = parse_exact_poll("Опитування: Що беремо? Варіанти: лате, какао, матча")
    assert labeled is not None
    assert labeled.options == ("лате", "какао", "матча")
    assert parse_exact_poll("Юко, зроби опитування") is None
    corrected = parse_exact_poll("Питання: Що беремо?\n1. лате\n2. какао")
    assert corrected is not None
    assert corrected.question == "Що беремо?"
    assert "Питання:" not in corrected.question
    assert corrected.options == ("лате", "какао")


async def _wired(sessions, *, drafter: FakePollDrafter | None = None, client: FakePollClient | None = None):
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    pending = PostgresPendingActionRepository(sessions)
    messages = PostgresMessageRepository(sessions)
    moderation = PostgresModerationRepository(sessions)
    await moderation.seed_defaults_if_empty()
    fake_drafter = drafter or FakePollDrafter()
    fake_client = client or FakePollClient()
    polls = PollService(pending, messages, fake_drafter, client=fake_client)
    turns, reply, intent, _vibe = await build_turns(sessions)
    turns._polls = polls
    callbacks = CallbackService(
        pending,
        MemoryService(PostgresFactRepository(sessions), pending),
        PrivacyService(users),
        users,
        polls=polls,
    )
    return turns, polls, callbacks, fake_drafter, fake_client, reply, intent, pending


def _tokens(screen) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for row in screen.rows:
        for button in row:
            parsed = parse_callback(button.callback_data)
            if parsed:
                found.append(parsed)
    return found


async def _tap(
    callbacks: CallbackService,
    screen,
    verb: str,
    actor: int = 7,
    chat_id: int = -100,
    language_code: str | None = None,
):
    for token, found_verb in _tokens(screen):
        if found_verb == verb:
            return await callbacks.handle(
                f"cb:{token}:{verb}",
                actor,
                chat_id=chat_id,
                language_code=language_code,
            )
    raise AssertionError(f"no button for {verb}")


@pytest.mark.asyncio
async def test_poll_ask_drafts_from_recent_chat(sessions) -> None:
    turns, polls, _callbacks, drafter, client, reply, _intent, pending = await _wired(sessions)
    messages = PostgresMessageRepository(sessions)
    await messages.add(chat_id=-100, thread_id=0, user_id=8, role="user", content="Давай Frieren")
    await messages.add(chat_id=-100, thread_id=0, user_id=9, role="user", content="Або Аптекарка")
    await messages.add(chat_id=-100, thread_id=0, user_id=8, role="user", content="Ще Dungeon Meshi")
    result = await turns.handle(turn(text="Юко, зроби опитування"))
    assert result.kind == "poll"
    assert result.poll_prompt is not None
    assert "Чернетка опитування" in result.poll_prompt.screen.text
    assert "Frieren" in result.poll_prompt.screen.text
    assert "Аптекарка" in result.poll_prompt.screen.text
    assert drafter.calls == 1
    assert "Frieren" in drafter.last_context
    assert client.sent == []
    assert reply.calls == 0
    verbs = {verb for _token, verb in _tokens(result.poll_prompt.screen)}
    assert verbs == {"yes", "fix", "no"}
    open_drafts = await pending.list_open_for_owner(7, kind="poll_draft")
    assert open_drafts


@pytest.mark.asyncio
async def test_correction_updates_the_draft(sessions) -> None:
    turns, polls, _callbacks, drafter, client, _reply, _intent, _pending = await _wired(sessions)
    drafted = await turns.handle(turn(text="Юко, зроби опитування"))
    assert drafted.poll_prompt is not None
    await polls.bind_prompts(drafted.poll_prompt.prompt_ids, 50, drafted.poll_prompt.reply_id, 50)
    corrected = await turns.handle(
        turn(
            text="Питання: Що беремо?\n1. лате\n2. какао",
            telegram_message_id=11,
            reply_to_message_id=50,
            reply_to_user_id=99,
        )
    )
    assert corrected.kind == "poll"
    assert corrected.poll_prompt is not None
    assert corrected.staff_case is None
    assert "Що беремо?" in corrected.poll_prompt.screen.text
    assert "Питання:" not in corrected.poll_prompt.screen.text
    assert "лате" in corrected.poll_prompt.screen.text
    assert "какао" in corrected.poll_prompt.screen.text
    assert client.sent == []
    assert drafter.calls == 1


@pytest.mark.asyncio
async def test_confirm_sends_native_non_anonymous_poll(sessions) -> None:
    turns, polls, callbacks, _drafter, client, _reply, _intent, _pending = await _wired(
        sessions,
        drafter=FakePollDrafter(
            PollDraft(question="Що дивимось сьогодні?", options=("Frieren", "Аптекарка"), language="uk")
        ),
    )
    drafted = await turns.handle(turn(text="Юко, зроби опитування"))
    assert drafted.poll_prompt is not None
    outcome = await _tap(callbacks, drafted.poll_prompt.screen, "yes")
    assert outcome.changed is True
    assert client.sent
    sent = client.sent[0]
    assert sent["question"] == "Що дивимось сьогодні?"
    assert sent["options"] == ("Frieren", "Аптекарка")
    assert sent["is_anonymous"] is False
    assert sent["chat_id"] == -100
    assert "Надіслала опитування" in (outcome.edit.text if outcome.edit else "")


@pytest.mark.asyncio
async def test_cancel_does_not_send_poll(sessions) -> None:
    turns, _polls, callbacks, _drafter, client, _reply, _intent, pending = await _wired(sessions)
    drafted = await turns.handle(turn(text="Юко, зроби опитування"))
    assert drafted.poll_prompt is not None
    outcome = await _tap(callbacks, drafted.poll_prompt.screen, "no")
    assert outcome.changed is True
    assert "скасовано" in (outcome.edit.text if outcome.edit else "").casefold()
    assert client.sent == []
    assert await pending.list_open_for_owner(7, kind="poll_draft") == []


@pytest.mark.asyncio
async def test_missing_poll_ask_does_nothing(sessions) -> None:
    turns, _polls, _callbacks, drafter, client, reply, _intent, pending = await _wired(sessions)
    hello = await turns.handle(turn(text="Юко, привіт"))
    assert hello.kind != "poll"
    assert hello.poll_prompt is None
    aside = await turns.handle(turn(text="Юко, опитування було цікаве", telegram_message_id=12))
    assert aside.kind != "poll"
    assert aside.poll_prompt is None
    assert drafter.calls == 0
    assert client.sent == []
    assert reply.calls >= 1
    assert await pending.list_open_for_owner(7, kind="poll_draft") == []


@pytest.mark.asyncio
async def test_exact_question_and_options_send_without_draft(sessions) -> None:
    turns, _polls, _callbacks, drafter, client, reply, _intent, _pending = await _wired(sessions)
    result = await turns.handle(
        turn(
            text=(
                "Юко, зроби опитування:\n"
                "Що дивимось сьогодні?\n"
                "1. Frieren\n"
                "2. Аптекарка"
            )
        )
    )
    assert result.kind == "poll_sent"
    assert result.poll_prompt is None
    assert drafter.calls == 0
    assert reply.calls == 0
    assert len(client.sent) == 1
    assert client.sent[0]["is_anonymous"] is False
    assert client.sent[0]["options"] == ("Frieren", "Аптекарка")


@pytest.mark.asyncio
async def test_second_poll_ask_while_draft_open_does_not_send(sessions) -> None:
    turns, _polls, _callbacks, drafter, client, _reply, _intent, _pending = await _wired(sessions)
    first = await turns.handle(turn(text="Юко, зроби опитування"))
    second = await turns.handle(turn(text="Юко, зроби опитування", telegram_message_id=13))
    assert first.poll_prompt is not None
    assert second.poll_prompt is not None
    assert client.sent == []
    assert drafter.calls == 1


@pytest.mark.asyncio
async def test_poll_callbacks_stay_ukrainian_when_telegram_language_is_en(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    pending = PostgresPendingActionRepository(sessions)
    messages = PostgresMessageRepository(sessions)
    moderation = PostgresModerationRepository(sessions)
    await moderation.seed_defaults_if_empty()
    polls = PollService(pending, messages, FakePollDrafter(), client=FakePollClient())
    turns, _reply, _intent, _vibe = await build_turns(sessions)
    turns._polls = polls
    callbacks = CallbackService(
        pending,
        MemoryService(PostgresFactRepository(sessions), pending),
        PrivacyService(users),
        users,
        polls=polls,
    )

    async def draft():
        result = await turns.handle(
            turn(text="Юко, зроби опитування", language_code="en", telegram_message_id=20)
        )
        assert result.kind == "poll"
        assert result.poll_prompt is not None
        assert "Чернетка опитування" in result.poll_prompt.screen.text
        return result.poll_prompt.screen

    fix = await _tap(callbacks, await draft(), "fix", language_code="en")
    assert fix.edit is not None
    assert fix.edit.text == "Напиши виправлення у відповіді."
    assert "Reply with the correction." not in fix.edit.text

    cancelled = await _tap(callbacks, await draft(), "no", language_code="en")
    assert cancelled.edit is not None
    assert cancelled.edit.text == "Опитування скасовано."
    assert "The poll was cancelled." not in cancelled.edit.text

    sent = await _tap(callbacks, await draft(), "yes", language_code="en")
    assert sent.edit is not None
    assert sent.edit.text == "Надіслала опитування."
    assert "Poll sent." not in sent.edit.text


@pytest.mark.asyncio
async def test_poll_callbacks_use_saved_english(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    await users.set_preferred_language(7, "en")
    pending = PostgresPendingActionRepository(sessions)
    messages = PostgresMessageRepository(sessions)
    moderation = PostgresModerationRepository(sessions)
    await moderation.seed_defaults_if_empty()
    client = FakePollClient()
    polls = PollService(
        pending,
        messages,
        FakePollDrafter(
            PollDraft(
                question="What are we watching today?",
                options=("Frieren", "Apothecary"),
                language="en",
            )
        ),
        client=client,
    )
    turns, _reply, _intent, _vibe = await build_turns(sessions)
    turns._polls = polls
    callbacks = CallbackService(
        pending,
        MemoryService(PostgresFactRepository(sessions), pending),
        PrivacyService(users),
        users,
        polls=polls,
    )
    drafted = await turns.handle(
        turn(text="Yuko, make a poll", language_code="uk", telegram_message_id=21)
    )
    assert drafted.poll_prompt is not None
    assert "Poll draft." in drafted.poll_prompt.screen.text
    outcome = await _tap(callbacks, drafted.poll_prompt.screen, "yes", language_code="uk")
    assert outcome.edit is not None
    assert outcome.edit.text == "Poll sent."
    assert client.sent


@pytest.mark.asyncio
async def test_correction_from_model_strips_pytannia_prefix(sessions) -> None:
    turns, polls, _callbacks, drafter, client, _reply, _intent, _pending = await _wired(
        sessions,
        drafter=FakePollDrafter(
            PollDraft(
                question="Питання: Що дивимось сьогодні?",
                options=("Frieren", "Аптекарка"),
                language="uk",
            )
        ),
    )
    drafted = await turns.handle(turn(text="Юко, зроби опитування"))
    assert drafted.poll_prompt is not None
    await polls.bind_prompts(drafted.poll_prompt.prompt_ids, 50, drafted.poll_prompt.reply_id, 50)
    # Live café correction: unlabeled options so parse_exact_poll falls through to the drafter.
    corrected = await turns.handle(
        turn(
            text="Питання: Що дивимось сьогодні?\nFrieren\nАптекарка",
            telegram_message_id=11,
            reply_to_message_id=50,
            reply_to_user_id=99,
        )
    )
    assert corrected.kind == "poll"
    assert corrected.poll_prompt is not None
    assert "Що дивимось сьогодні?" in corrected.poll_prompt.screen.text
    assert "Питання:" not in corrected.poll_prompt.screen.text
    assert client.sent == []
    assert drafter.last_correction is not None


GENSHIN_POLL_ASK = "Юко зроби опитування хто з персонажів Геншин Імпакт краще"
PRIMARCH_POLL_ASK = "Юко зроби опитування хто з Примархів краще"
FRIEREN_WATCH_DRAFT = PollDraft(
    question="Що дивимось сьогодні?",
    options=("Frieren", "Аптекарка"),
    language="uk",
)


def test_poll_spam_guard_is_ninety_seconds_for_the_same_repeat() -> None:
    assert SEND_COOLDOWN == timedelta(seconds=90)
    guard = PollSpamGuard()
    sent_at = datetime(2026, 12, 19, 15, 0, tzinfo=timezone.utc)
    ask = poll_ask_key(GENSHIN_POLL_ASK)
    draft = PollDraft(
        question="Хто з персонажів Genshin Impact краще?",
        options=("Райден", "Фуріна"),
        language="uk",
    )
    guard.note_ask(-100, ask)
    guard.mark(-100, draft_key=poll_draft_key(draft), now=sent_at)
    assert guard.cooling_ask(-100, ask, now=sent_at + timedelta(seconds=30))
    assert guard.cooling_draft(-100, poll_draft_key(draft), now=sent_at + timedelta(seconds=30))
    other_ask = poll_ask_key("Юко, зроби опитування що дивимось сьогодні")
    assert not guard.cooling_ask(-100, other_ask, now=sent_at + timedelta(seconds=30))
    other_draft = PollDraft(question="Що дивимось сьогодні?", options=("Frieren", "Аптекарка"), language="uk")
    assert not guard.cooling_draft(-100, poll_draft_key(other_draft), now=sent_at + timedelta(seconds=30))
    later = sent_at + SEND_COOLDOWN
    assert not guard.cooling_ask(-100, ask, now=later)
    assert not guard.cooling_draft(-100, poll_draft_key(draft), now=later)


@pytest.mark.asyncio
async def test_genshin_poll_ask_drafts_instead_of_sending(sessions) -> None:
    turns, _polls, _callbacks, drafter, client, reply, _intent, _pending = await _wired(sessions)
    result = await turns.handle(turn(text=GENSHIN_POLL_ASK, language_code="en"))
    assert looks_like_poll_ask(GENSHIN_POLL_ASK)
    assert parse_exact_poll(GENSHIN_POLL_ASK) is None
    assert result.kind == "poll"
    assert result.poll_prompt is not None
    assert result.messages[0].text != "Poll sent."
    assert "Чернетка опитування" in result.poll_prompt.screen.text
    assert "Poll sent." not in result.poll_prompt.screen.text
    verbs = {verb for _token, verb in _tokens(result.poll_prompt.screen)}
    assert verbs == {"yes", "fix", "no"}
    assert drafter.calls == 1
    assert client.sent == []
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_repeat_same_poll_ask_keeps_short_ukrainian_cooldown(sessions) -> None:
    turns, polls, callbacks, _drafter, client, _reply, _intent, _pending = await _wired(
        sessions,
        drafter=FakePollDrafter(
            PollDraft(
                question="Хто з персонажів Genshin Impact краще?",
                options=("Райден", "Фуріна"),
                language="uk",
            )
        ),
    )
    drafted = await turns.handle(turn(text=GENSHIN_POLL_ASK, language_code="en"))
    assert drafted.poll_prompt is not None
    sent = await _tap(callbacks, drafted.poll_prompt.screen, "yes", language_code="en")
    assert sent.edit is not None
    assert sent.edit.text == "Надіслала опитування."
    assert "Poll sent." not in sent.edit.text
    assert len(client.sent) == 1
    repeat = await turns.handle(
        turn(text=GENSHIN_POLL_ASK, language_code="en", telegram_message_id=14)
    )
    assert repeat.kind == "poll"
    assert repeat.poll_prompt is None
    assert repeat.messages[0].text == "Щойно вже було опитування. Зачекай трохи, будь ласка."
    assert "A poll just went out." not in repeat.messages[0].text
    assert len(client.sent) == 1
    assert polls._spam.cooling_ask(-100, poll_ask_key(GENSHIN_POLL_ASK))


@pytest.mark.asyncio
async def test_different_poll_ask_after_send_is_allowed(sessions) -> None:
    turns, _polls, callbacks, _drafter, client, _reply, _intent, _pending = await _wired(
        sessions,
        drafter=FakePollDrafter(
            PollDraft(
                question="Хто з персонажів Genshin Impact краще?",
                options=("Райден", "Фуріна"),
                language="uk",
            )
        ),
    )
    drafted = await turns.handle(turn(text=GENSHIN_POLL_ASK, language_code="en"))
    assert drafted.poll_prompt is not None
    await _tap(callbacks, drafted.poll_prompt.screen, "yes", language_code="en")
    assert len(client.sent) == 1
    nxt = await turns.handle(
        turn(text="Юко, зроби опитування що дивимось сьогодні", language_code="en", telegram_message_id=15)
    )
    assert nxt.kind == "poll"
    assert nxt.poll_prompt is not None
    assert "Чернетка опитування" in nxt.poll_prompt.screen.text
    assert "Зачекай трохи" not in nxt.poll_prompt.screen.text
    assert len(client.sent) == 1


@pytest.mark.asyncio
async def test_same_draft_double_send_is_guarded(sessions) -> None:
    turns, polls, _callbacks, _drafter, client, _reply, _intent, _pending = await _wired(sessions)
    exact = (
        "Юко, зроби опитування:\n"
        "Що дивимось сьогодні?\n"
        "1. Frieren\n"
        "2. Аптекарка"
    )
    first = await turns.handle(turn(text=exact, language_code="en"))
    assert first.kind == "poll_sent"
    assert first.messages[0].text == "Надіслала опитування."
    assert "Poll sent." not in first.messages[0].text
    again = await polls._send_now(
        turn(text=exact, language_code="en", telegram_message_id=16),
        PollDraft(question="Що дивимось сьогодні?", options=("Frieren", "Аптекарка"), language="uk"),
        "en",
    )
    assert again.kind == "poll"
    assert again.messages[0].text == "Щойно вже було опитування. Зачекай трохи, будь ласка."
    assert len(client.sent) == 1


@pytest.mark.asyncio
async def test_latin_confirm_keeps_ukrainian_poll_sent_copy(sessions) -> None:
    turns, polls, _callbacks, _drafter, client, _reply, _intent, _pending = await _wired(
        sessions,
        drafter=FakePollDrafter(
            PollDraft(question="Що дивимось сьогодні?", options=("Frieren", "Аптекарка"), language="uk")
        ),
    )
    drafted = await turns.handle(turn(text="Юко, зроби опитування", language_code="en"))
    assert drafted.poll_prompt is not None
    await polls.bind_prompts(drafted.poll_prompt.prompt_ids, 50, drafted.poll_prompt.reply_id, 50)
    confirmed = await turns.handle(
        turn(
            text="ok",
            language_code="en",
            telegram_message_id=17,
            reply_to_message_id=50,
            reply_to_user_id=99,
        )
    )
    assert confirmed.kind == "poll_sent"
    assert confirmed.messages[0].text == "Надіслала опитування."
    assert confirmed.messages[0].text != "Poll sent."
    assert client.sent


def test_live_poll_asks_are_named_topics() -> None:
    assert looks_like_poll_ask(GENSHIN_POLL_ASK)
    assert looks_like_poll_ask(PRIMARCH_POLL_ASK)
    assert named_poll_topic(GENSHIN_POLL_ASK) is not None
    assert named_poll_topic(PRIMARCH_POLL_ASK) is not None
    assert not poll_ask_uses_recent_chat(GENSHIN_POLL_ASK)
    assert not poll_ask_uses_recent_chat(PRIMARCH_POLL_ASK)
    assert poll_ask_uses_recent_chat("Юко, зроби опитування")
    assert poll_ask_uses_recent_chat("Юко, зроби опитування що дивимось сьогодні")
    genshin = named_poll_draft(GENSHIN_POLL_ASK, language="uk")
    primarch = named_poll_draft(PRIMARCH_POLL_ASK, language="uk")
    assert genshin is not None
    assert primarch is not None
    assert "Genshin" in genshin.question
    assert "Райден" in genshin.options
    assert "Фуріна" in genshin.options
    assert "Примарх" in primarch.question
    assert "Гілліман" in primarch.options
    assert not draft_matches_ask(GENSHIN_POLL_ASK, FRIEREN_WATCH_DRAFT)
    assert not draft_matches_ask(PRIMARCH_POLL_ASK, FRIEREN_WATCH_DRAFT)
    assert not draft_matches_ask(PRIMARCH_POLL_ASK, genshin)


async def _seed_frieren_chat(sessions) -> None:
    messages = PostgresMessageRepository(sessions)
    await messages.add(chat_id=-100, thread_id=0, user_id=8, role="user", content="Давай Frieren")
    await messages.add(chat_id=-100, thread_id=0, user_id=9, role="user", content="Або Аптекарка")
    await messages.add(
        chat_id=-100,
        thread_id=0,
        user_id=8,
        role="user",
        content="Що дивимось сьогодні?",
    )


def _assert_genshin_draft(text: str) -> None:
    assert "Чернетка опитування" in text
    assert "Райден" in text
    assert "Фуріна" in text
    assert "Ху Тао" in text
    assert "Що дивимось сьогодні?" not in text
    assert "Frieren" not in text
    assert "Аптекарка" not in text


def _assert_primarch_draft(text: str) -> None:
    assert "Чернетка опитування" in text
    assert "Примарх" in text
    assert "Гілліман" in text
    assert "Магнус" in text
    assert "Що дивимось сьогодні?" not in text
    assert "Frieren" not in text
    assert "Аптекарка" not in text
    assert "Райден" not in text


@pytest.mark.asyncio
async def test_genshin_poll_ask_drafts_genshin_characters_not_recent_frieren(sessions) -> None:
    await _seed_frieren_chat(sessions)
    turns, _polls, _callbacks, drafter, client, reply, _intent, _pending = await _wired(
        sessions,
        drafter=FakePollDrafter(FRIEREN_WATCH_DRAFT),
    )
    result = await turns.handle(turn(text=GENSHIN_POLL_ASK, language_code="en"))
    assert result.kind == "poll"
    assert result.poll_prompt is not None
    _assert_genshin_draft(result.poll_prompt.screen.text)
    assert drafter.last_ask == GENSHIN_POLL_ASK
    assert client.sent == []
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_primarch_poll_ask_replaces_open_unrelated_draft(sessions) -> None:
    await _seed_frieren_chat(sessions)
    turns, _polls, _callbacks, drafter, client, reply, _intent, pending = await _wired(
        sessions,
        drafter=FakePollDrafter(FRIEREN_WATCH_DRAFT),
    )
    first = await turns.handle(turn(text=GENSHIN_POLL_ASK, language_code="en"))
    assert first.poll_prompt is not None
    _assert_genshin_draft(first.poll_prompt.screen.text)
    second = await turns.handle(
        turn(text=PRIMARCH_POLL_ASK, language_code="en", telegram_message_id=18)
    )
    assert second.kind == "poll"
    assert second.poll_prompt is not None
    _assert_primarch_draft(second.poll_prompt.screen.text)
    assert client.sent == []
    assert reply.calls == 0
    open_drafts = await pending.list_open_for_owner(7, kind="poll_draft")
    assert len(open_drafts) == 1
    payload = open_drafts[0].payload
    assert payload["question"] == "Хто з Примархів краще?"
    assert "Frieren" not in payload["options"]
    assert drafter.calls == 2


@pytest.mark.asyncio
async def test_stale_frieren_draft_without_ask_key_is_replaced(sessions) -> None:
    turns, _polls, _callbacks, _drafter, client, _reply, _intent, pending = await _wired(
        sessions,
        drafter=FakePollDrafter(FRIEREN_WATCH_DRAFT),
    )
    await pending.add(
        kind="poll_draft",
        chat_id=-100,
        owner_user_id=7,
        thread_id=0,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=6),
        payload=FRIEREN_WATCH_DRAFT.as_payload(),
    )
    result = await turns.handle(turn(text=GENSHIN_POLL_ASK, language_code="en"))
    assert result.poll_prompt is not None
    _assert_genshin_draft(result.poll_prompt.screen.text)
    assert client.sent == []


@pytest.mark.asyncio
async def test_replying_with_a_new_poll_ask_drafts_that_ask(sessions) -> None:
    await _seed_frieren_chat(sessions)
    turns, polls, _callbacks, _drafter, client, _reply, _intent, _pending = await _wired(
        sessions,
        drafter=FakePollDrafter(FRIEREN_WATCH_DRAFT),
    )
    drafted = await turns.handle(turn(text=GENSHIN_POLL_ASK, language_code="en"))
    assert drafted.poll_prompt is not None
    await polls.bind_prompts(drafted.poll_prompt.prompt_ids, 50, drafted.poll_prompt.reply_id, 50)
    replied = await turns.handle(
        turn(
            text=PRIMARCH_POLL_ASK,
            language_code="en",
            telegram_message_id=19,
            reply_to_message_id=50,
            reply_to_user_id=99,
        )
    )
    assert replied.kind == "poll"
    assert replied.poll_prompt is not None
    _assert_primarch_draft(replied.poll_prompt.screen.text)
    assert client.sent == []
