"""Short questions get short replies; a real request can still be fuller."""

from __future__ import annotations

import pytest

from tests.yuko.fakes import FakeIntent, FakeReply, FakeWeb
from tests.yuko.helpers import build_turns, turn
from yuko.domain.reply_length import BRIEF_MAX_CHARS, ReplyLength, ReplyLengthPolicy
from yuko.domain.turn import ReplyDraft
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.prompt_rules import PostgresPromptRuleRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.persona import PersonaBuilder
from yuko.services.stickers import StickerCatalog

POLICY = ReplyLengthPolicy()

LIVE_ASK = "Юко чого так"
CONTROL_ASK = (
    "Юко, розкажи детально що пропонують у цій новині про реєстр рахунків і які там ризики"
)
FORWARDED_NEWS = (
    "[переслано] Уряд пропонує реєстр банківських рахунків фізичних осіб: "
    "облік відкритих рахунків, залишки та рух коштів."
)
LIVE_LECTURE = (
    "Пропонують загальнонаціональний реєстр банківських рахунків, щоб бачити, "
    "хто який рахунок має. Це нібито наблизить Україну до стандартів SEPA. "
    "Окремо лишаються питання захисту персональних даних і банківської таємниці. "
    "Є сумніви, чи такий облік взагалі конституційний. "
    "А в цьому чаті можна ще поговорити про аніме і Steam."
)
BRIEF_TAKE = "Бо хочуть реєстр рахунків — щоб бачити, хто чим володіє."
FULLER_ANSWER = (
    "У новині пропонують реєстр банківських рахунків фізичних осіб. "
    "Там мають бути відкриті рахунки, залишки і рух коштів. "
    "Ризик у тому, що банківська таємниця звужується, а витік такого реєстру "
    "буде вже не дрібницею. Конституційність теж під питанням, бо це широкий "
    "доступ держави до приватних фінансів."
)


def test_live_short_question_is_brief_and_control_stays_open() -> None:
    assert POLICY.classify(LIVE_ASK) is ReplyLength.BRIEF
    assert POLICY.classify("чого так") is ReplyLength.BRIEF
    assert POLICY.classify("Юко, чому?") is ReplyLength.BRIEF
    assert POLICY.classify("серйозно?") is ReplyLength.BRIEF
    assert POLICY.classify(CONTROL_ASK) is ReplyLength.OPEN
    assert POLICY.classify("Юко, що таке реєстр рахунків?") is ReplyLength.OPEN
    assert POLICY.classify("Юко, погугли реєстр рахунків") is ReplyLength.OPEN
    assert POLICY.classify("Юко, новини") is ReplyLength.OPEN
    assert POLICY.classify("говіркою", chat_type="supergroup") is ReplyLength.BRIEF
    assert POLICY.classify("Юко, як там вечір?", chat_type="supergroup") is ReplyLength.BRIEF
    assert POLICY.classify("Юко, хто виграв Steam Awards?", chat_type="group") is ReplyLength.BRIEF
    assert POLICY.classify(CONTROL_ASK, chat_type="supergroup") is ReplyLength.OPEN
    assert POLICY.classify(
        "Юко це серйозні речі 😂 а не судо наука", chat_type="supergroup"
    ) is ReplyLength.BRIEF
    assert POLICY.classify("Інколи виклик", chat_type="supergroup") is ReplyLength.BRIEF
    assert POLICY.is_joke_ask("Юко це серйозні речі 😂 а не судо наука")
    assert POLICY.is_joke_ask("Інколи виклик")
    assert POLICY.is_short_reaction("Юко чого так")
    assert not POLICY.is_short_reaction("Юко, хто виграв Steam Awards?")
    assert not POLICY.is_short_reaction("find Frieren anime?")
    assert POLICY.classify("find Frieren anime?") is ReplyLength.OPEN
    assert POLICY.classify("I find this odd", chat_type="supergroup") is ReplyLength.BRIEF
    assert POLICY.classify("finding the menu", chat_type="supergroup") is ReplyLength.BRIEF


def test_brief_fit_keeps_the_fact_and_drops_the_lecture() -> None:
    fitted = POLICY.fit(LIVE_LECTURE, ask=LIVE_ASK, length=ReplyLength.BRIEF)
    assert "реєстр" in fitted.lower()
    assert "аніме" not in fitted.lower()
    assert "steam" not in fitted.lower()
    assert "конституц" not in fitted.lower()
    assert fitted.count(".") + fitted.count("!") + fitted.count("?") <= 2
    assert len(fitted) < len(LIVE_LECTURE)
    kept = POLICY.fit(FULLER_ANSWER, ask=CONTROL_ASK, length=ReplyLength.OPEN)
    assert kept == FULLER_ANSWER
    already_short = POLICY.fit(BRIEF_TAKE, ask=LIVE_ASK, length=ReplyLength.BRIEF)
    assert already_short == BRIEF_TAKE
    apology_wall = (
        "А, говіркою — це говірка, не гірка кава. "
        "Вибач, будь ласка, я знову помилилась. "
        "Обіцяю більше не вигадувати новини Steam і говорити коротше. "
        "Можемо ще поговорити про аніме, якщо хочеш."
    )
    corrected = POLICY.fit(apology_wall, ask="говіркою", length=ReplyLength.BRIEF)
    assert "говіркою" in corrected.lower() or "говірка" in corrected.lower()
    assert "обіцяю" not in corrected.lower()
    assert "аніме" not in corrected.lower()
    assert corrected.count(".") + corrected.count("!") + corrected.count("?") <= 2


TAROT_JOKE_ASK = "Юко це серйозні речі 😂 а не судо наука"
TAROT_LECTURE = (
    "Жарт зрозуміла: у чаті це звучить серйозніше, ніж картинка на скатертині. "
    "Вибач, я знову відповіла надто сухо. "
    "Законопроєкт про штрафи за платне ворожіння — це окрема юридична тема. "
    "Варто пам'ятати, що карти Таро самі по собі лишаються символічними. "
    "Обіцяю далі говорити як судова наука, а не як кафе."
)
TAROT_JOKE_TAKE = "Серйозні речі лишаю картам. Я тут лише тасую колоду."


def test_tarot_joke_drops_the_lecture_and_the_stacked_apology() -> None:
    fitted = POLICY.fit(TAROT_LECTURE, ask=TAROT_JOKE_ASK, length=ReplyLength.BRIEF)
    lowered = fitted.lower()
    assert "вибач" not in lowered
    assert "обіцяю" not in lowered
    assert "законопроєкт" not in lowered
    assert "штраф" not in lowered
    assert fitted.count(".") + fitted.count("!") + fitted.count("?") <= 2
    kept = POLICY.fit(TAROT_JOKE_TAKE, ask=TAROT_JOKE_ASK, length=ReplyLength.BRIEF)
    assert kept == TAROT_JOKE_TAKE


def _assert_not_mid_word(original: str, fitted: str) -> None:
    body = fitted[:-1] if fitted.endswith("…") else fitted
    body = body.rstrip()
    assert body
    assert original.startswith(body)
    rest = original[len(body) :]
    if rest and body[-1].isalnum() and rest[0].isalnum():
        raise AssertionError(f"clipped reply ends mid-word: {fitted!r}")


FIRST_FITS = "Бо хочуть реєстр рахунків — щоб бачити, хто чим володіє."
SECOND_OVER_BUDGET = (
    "Це окрема довга історія про банківську таємницю, захист персональних даних "
    "і конституційність такого широкого обліку, тож тут легко піти в лекцію "
    "замість короткої відповіді на просте питання про реєстр рахунків у цій новині."
)
LONG_FIRST_SENTENCE = (
    "Пропонують загальнонаціональний реєстр банківських рахунків фізичних осіб, "
    "щоб держава бачила відкриті рахунки, залишки і рух коштів, а також хто яким "
    "рахунком користується в кожному банку країни і за кордоном, і це нібито "
    "наблизить Україну до стандартів SEPA та прозорості фінансових потоків громадян."
)


def test_clipped_short_reply_never_ends_mid_word() -> None:
    reply = LONG_FIRST_SENTENCE
    assert len(reply) > BRIEF_MAX_CHARS
    # Leave room for «…»; that window still lands inside a word.
    cut_at = BRIEF_MAX_CHARS - 1
    assert reply[cut_at - 1].isalnum() and reply[cut_at].isalnum()
    fitted = POLICY.fit(reply, ask="чого так", length=ReplyLength.BRIEF)
    _assert_not_mid_word(reply, fitted)
    assert len(fitted) <= BRIEF_MAX_CHARS
    assert "фінансов" not in fitted or "фінансових" in fitted


def test_clip_drops_a_whole_sentence_when_that_fits() -> None:
    reply = f"{FIRST_FITS} {SECOND_OVER_BUDGET}"
    assert len(FIRST_FITS) <= BRIEF_MAX_CHARS
    assert len(reply) > BRIEF_MAX_CHARS
    fitted = POLICY.fit(reply, ask="чого так", length=ReplyLength.BRIEF)
    assert fitted == FIRST_FITS
    assert "таємницю" not in fitted
    assert not fitted.endswith("…")


def test_unavoidable_hard_clip_ends_with_ellipsis() -> None:
    reply = LONG_FIRST_SENTENCE
    assert len(reply) > BRIEF_MAX_CHARS
    fitted = POLICY.fit(reply, ask="чого так", length=ReplyLength.BRIEF)
    assert fitted.endswith("…")
    assert len(fitted) <= BRIEF_MAX_CHARS
    _assert_not_mid_word(reply, fitted)
    no_space = "а" * (BRIEF_MAX_CHARS + 20)
    hard = POLICY.fit(no_space, ask="чого так", length=ReplyLength.BRIEF)
    assert hard.endswith("…")
    assert len(hard) <= BRIEF_MAX_CHARS


@pytest.mark.asyncio
async def test_group_persona_asks_for_a_brief_take_on_a_short_question(sessions) -> None:
    builder = PersonaBuilder(
        PostgresPromptRuleRepository(sessions),
        PostgresMenuRepository(sessions),
        StickerCatalog.load(),
    )
    brief = await builder.build(
        chat_type="supergroup",
        language="uk",
        vibe=None,
        context="(none)",
        reply_length=ReplyLength.BRIEF,
    )
    lowered = brief.lower()
    assert "pg-17" in lowered
    assert "brief take" in lowered
    assert "do not lecture" in lowered
    assert "topic switches" in lowered
    fuller = await builder.build(
        chat_type="supergroup",
        language="uk",
        vibe=None,
        context="(none)",
        reply_length=ReplyLength.OPEN,
    )
    assert "fuller answer is fine" in fuller.lower()
    assert "brief take in one or two" not in fuller.lower()
    assert "light joke or light flirt" in brief.lower()
    assert "do not invent news" in brief.lower()
    assert "match the room" in brief.lower()
    assert "joke or tease" in brief.lower()


@pytest.mark.asyncio
async def test_live_chogo_tak_after_news_gets_a_short_reply(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Oleksandr")
    await users.upsert(user_id=8, first_name="News")
    messages = PostgresMessageRepository(sessions)
    await messages.add(
        chat_id=-100,
        thread_id=0,
        user_id=8,
        role="user",
        content=FORWARDED_NEWS,
        telegram_message_id=1,
    )
    web = FakeWeb()
    reply = FakeReply(ReplyDraft(text=LIVE_LECTURE, language="uk"))
    turns, fake, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="web_search", query="реєстр банківських рахунків"),
        reply=reply,
        web=web,
    )
    result = await turns.handle(turn(text=LIVE_ASK, display_name="Oleksandr"))
    assert result.kind == "reply"
    delivered = result.messages[0].text
    assert "реєстр" in delivered.lower()
    assert "аніме" not in delivered.lower()
    assert "steam" not in delivered.lower()
    assert "конституц" not in delivered.lower()
    assert delivered.count(".") <= 2
    assert len(delivered) < len(LIVE_LECTURE)
    assert "brief take" in fake.last_system.lower()
    assert "do not lecture" in fake.last_system.lower()
    assert web.context_calls == []
    assert "reply_length" in result.steps
    stored = await messages.recent_in_thread(-100, 0)
    assistant = [row.content for row in stored if row.role == "assistant"]
    assert assistant == [delivered]


@pytest.mark.asyncio
async def test_real_request_still_gets_the_fuller_answer(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Oleksandr")
    await users.upsert(user_id=8, first_name="News")
    messages = PostgresMessageRepository(sessions)
    await messages.add(
        chat_id=-100,
        thread_id=0,
        user_id=8,
        role="user",
        content=FORWARDED_NEWS,
        telegram_message_id=1,
    )
    reply = FakeReply(ReplyDraft(text=FULLER_ANSWER, language="uk"))
    turns, fake, _intent, _vibe = await build_turns(sessions, reply=reply)
    result = await turns.handle(turn(text=CONTROL_ASK, display_name="Oleksandr"))
    assert result.kind == "reply"
    assert result.messages[0].text == FULLER_ANSWER
    assert "fuller answer is fine" in fake.last_system.lower()
    assert "brief take in one or two" not in fake.last_system.lower()
    assert "reply_length" not in result.steps


GROUP_WALL = (
    "Ну, вечір у кафе спокійний, можна трохи пофліртувати з постійними гостями. "
    "Кава вже майже закінчилась, але я все одно тримаю стійку. "
    "Вибач, що так довго думала над відповіддю. "
    "Обіцяю наступного разу писати коротше і не розтягувати розмову. "
    "Якщо хочеш, можемо ще поговорити про аніме і Steam."
)


@pytest.mark.asyncio
async def test_ordinary_group_chat_stays_short(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    reply = FakeReply(ReplyDraft(text=GROUP_WALL, language="uk"))
    turns, fake, _intent, _vibe = await build_turns(sessions, reply=reply)
    result = await turns.handle(turn(text="Юко, як там вечір?", display_name="Оля"))
    assert result.kind == "reply"
    delivered = result.messages[0].text
    assert "вечір" in delivered.lower() or "кафе" in delivered.lower()
    assert "обіцяю" not in delivered.lower()
    assert "аніме" not in delivered.lower()
    assert delivered.count(".") <= 2
    assert len(delivered) < len(GROUP_WALL)
    assert "brief take" in fake.last_system.lower()
    assert "reply_length" in result.steps


MISREAD_WALL = (
    "Гоіркою? Це ж гірка кава, зараз наллю еспресо без цукру. "
    "Вибач, я неправильно прочитала слово. "
    "Обіцяю більше не вигадувати Steam Awards і писати як людина, а не як довідник."
)


@pytest.mark.asyncio
async def test_misread_word_is_corrected_without_a_second_speech(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    reply = FakeReply(ReplyDraft(text=MISREAD_WALL, language="uk"))
    turns, _fake, _intent, _vibe = await build_turns(sessions, reply=reply)
    result = await turns.handle(turn(text="Юко, говіркою", display_name="Оля"))
    assert result.kind == "reply"
    delivered = result.messages[0].text
    assert "обіцяю" not in delivered.lower()
    assert "вибач" not in delivered.lower()
    assert delivered.count(".") <= 2
    assert len(delivered) < len(MISREAD_WALL)
    assert "reply_length" in result.steps


@pytest.mark.asyncio
async def test_tarot_chat_joke_stays_short_and_does_not_lecture(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Owner")
    reply = FakeReply(ReplyDraft(text=TAROT_LECTURE, language="uk"))
    turns, fake, _intent, _vibe = await build_turns(sessions, reply=reply)
    result = await turns.handle(
        turn(
            text=TAROT_JOKE_ASK,
            chat_id=-1001393208724,
            display_name="Owner",
        )
    )
    assert result.kind == "reply"
    delivered = result.messages[0].text
    lowered = delivered.lower()
    assert "вибач" not in lowered
    assert "обіцяю" not in lowered
    assert "законопроєкт" not in lowered
    assert "штраф" not in lowered
    assert delivered.count(".") + delivered.count("!") + delivered.count("?") <= 2
    assert "brief take" in fake.last_system.lower()
    assert "match the room" in fake.last_system.lower()
    assert "do not invent" in fake.last_system.lower()
    assert "reply_length" in result.steps


@pytest.mark.asyncio
async def test_inkoly_vyklyk_does_not_get_a_careful_lecture(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Owner")
    wall = (
        "Так, інколи люди жартують про виклик. "
        "Водночас платне ворожіння можуть штрафувати за новим законопроєктом. "
        "Важливо розуміти юридичну відповідальність і не плутати символ із наукою."
    )
    reply = FakeReply(ReplyDraft(text=wall, language="uk"))
    turns, fake, _intent, _vibe = await build_turns(sessions, reply=reply)
    result = await turns.handle(
        turn(text="Юко, інколи виклик", chat_id=-1001393208724, display_name="Owner")
    )
    delivered = result.messages[0].text
    assert "законопроєкт" not in delivered.lower()
    assert "штраф" not in delivered.lower()
    assert "відповідальн" not in delivered.lower()
    assert delivered.count(".") <= 2
    assert "reply_length" in result.steps
    assert "match the room" in fake.last_system.lower()

