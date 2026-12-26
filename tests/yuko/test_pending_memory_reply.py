"""A group reply must not disclose a fact that still needs private Save / Skip."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.types import Chat, Message, User

from tests.yuko.fakes import FakeReply, ordinary_fact
from tests.yuko.helpers import build_turns, turn
from yuko.domain.pending_memory import PendingMemoryReplyPolicy
from yuko.domain.turn import OutgoingMessage, RememberCandidate, ReplyDraft, TurnResult
from yuko.domain.view import ConfirmationPrompt, Screen
from yuko.i18n import en, uk
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.users import PostgresUserRepository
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


def _pending_ua() -> tuple[tuple[str, str], ...]:
    return ((UA_KEY, UA_VALUE),)


def _pending_en() -> tuple[tuple[str, str], ...]:
    return ((EN_KEY, EN_VALUE),)


def test_ukrainian_group_leak_is_replaced_without_the_fact() -> None:
    fitted = POLICY.fit(
        UA_LEAK,
        pending=_pending_ua(),
        chat_type="supergroup",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert fitted == uk.MEMORY_PENDING_GROUP_REPLY
    assert "Бузко" not in fitted
    assert "дракончик" not in fitted
    assert "Запам" not in fitted


def test_english_group_leak_is_replaced_without_the_fact() -> None:
    fitted = POLICY.fit(
        EN_LEAK,
        pending=_pending_en(),
        chat_type="group",
        hold=en.MEMORY_PENDING_GROUP_REPLY,
    )
    assert fitted == en.MEMORY_PENDING_GROUP_REPLY
    assert "Buzko" not in fitted
    assert "remembered" not in fitted.casefold()


def test_group_reply_without_the_pending_fact_stays() -> None:
    reply = "Гаразд, хай поки полежить у чернетці."
    assert (
        POLICY.fit(
            reply,
            pending=_pending_ua(),
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == reply
    )


def test_direct_chat_keeps_the_model_reply() -> None:
    assert (
        POLICY.fit(
            UA_LEAK,
            pending=_pending_ua(),
            chat_type="private",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == UA_LEAK
    )


def test_ordinary_save_without_pending_keeps_acknowledgement() -> None:
    reply = "Запам’ятала: твій улюблений тестовий напій — фіолетовий чай Лавандо."
    assert (
        POLICY.fit(
            reply,
            pending=(),
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == reply
    )


def test_short_pending_fact_does_not_match_inside_another_word() -> None:
    reply = "Матчастина каталогу тут ні до чого."
    assert (
        POLICY.fit(
            reply,
            pending=(("usual_drink", "матча"),),
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == reply
    )


def test_ukrainian_inflected_pending_fact_is_rewritten() -> None:
    reply = "Милий паперовий дракончик, хай зветься Бузком."
    fitted = POLICY.fit(
        reply,
        pending=_pending_ua(),
        chat_type="supergroup",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert fitted == uk.MEMORY_PENDING_GROUP_REPLY
    assert "Бузк" not in fitted
    assert "дракончик" not in fitted


def test_character_name_is_not_treated_as_a_saved_claim() -> None:
    reply = "Mai remembered the quiet ending, and Yui saved the last seat."
    assert (
        POLICY.fit(
            reply,
            pending=_pending_en(),
            chat_type="supergroup",
            hold=en.MEMORY_PENDING_GROUP_REPLY,
        )
        == reply
    )


def test_bare_english_saved_claim_is_rewritten() -> None:
    for reply in ("Saved.", "Remembered.", "Noted.", "Got it, saved."):
        fitted = POLICY.fit(
            reply,
            pending=_pending_en(),
            chat_type="group",
            hold=en.MEMORY_PENDING_GROUP_REPLY,
        )
        assert fitted == en.MEMORY_PENDING_GROUP_REPLY
        assert reply.rstrip(".") not in fitted


def test_unrelated_suffix_does_not_rewrite_the_group_reply() -> None:
    reply = "That classic ending still works."
    assert (
        POLICY.fit(
            reply,
            pending=(("note", "class"),),
            chat_type="supergroup",
            hold=en.MEMORY_PENDING_GROUP_REPLY,
        )
        == reply
    )
    uk_reply = "Це справді мило."
    assert (
        POLICY.fit(
            uk_reply,
            pending=(("note", "справ"),),
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == uk_reply
    )


def test_possessive_short_name_is_rewritten() -> None:
    fitted = POLICY.fit(
        "Yui's quiet ending still works.",
        pending=(("name", "Yui"),),
        chat_type="supergroup",
        hold=en.MEMORY_PENDING_GROUP_REPLY,
    )
    assert fitted == en.MEMORY_PENDING_GROUP_REPLY
    assert "Yui" not in fitted


def test_stored_ukrainian_inflection_matches_a_nominative_reply() -> None:
    fitted = POLICY.fit(
        "Милий паперовий дракончик, хай зветься Бузко.",
        pending=(("іграшка", "паперового дракончика звати Бузком"),),
        chat_type="supergroup",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert fitted == uk.MEMORY_PENDING_GROUP_REPLY
    assert "Бузко" not in fitted
    assert "дракончик" not in fitted


def test_transliterated_pending_name_is_rewritten() -> None:
    fitted = POLICY.fit(
        "Maybe named Buzko.",
        pending=_pending_ua(),
        chat_type="supergroup",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert fitted == uk.MEMORY_PENDING_GROUP_REPLY
    assert "Buzko" not in fitted
    reverse = POLICY.fit(
        "Хай зветься Бузко.",
        pending=(("name", "Buzko"),),
        chat_type="group",
        hold=en.MEMORY_PENDING_GROUP_REPLY,
    )
    assert reverse == en.MEMORY_PENDING_GROUP_REPLY
    assert "Бузко" not in reverse


def test_ukrainian_diminutive_and_short_inflection_are_rewritten() -> None:
    diminutive = POLICY.fit(
        "Милий дракончик.",
        pending=(("toy", "дракон"),),
        chat_type="supergroup",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert diminutive == uk.MEMORY_PENDING_GROUP_REPLY
    assert "дракон" not in diminutive
    short_name = POLICY.fit(
        "Зустріла Іру.",
        pending=(("name", "Іра"),),
        chat_type="supergroup",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert short_name == uk.MEMORY_PENDING_GROUP_REPLY
    assert "Іру" not in short_name
    tea = POLICY.fit(
        "Без чаю ніяк.",
        pending=(("drink", "чай"),),
        chat_type="group",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert tea == uk.MEMORY_PENDING_GROUP_REPLY
    assert "чаю" not in tea


def test_derived_english_form_is_rewritten() -> None:
    fitted = POLICY.fit(
        "She answered quietly.",
        pending=(("mood", "quiet"),),
        chat_type="supergroup",
        hold=en.MEMORY_PENDING_GROUP_REPLY,
    )
    assert fitted == en.MEMORY_PENDING_GROUP_REPLY
    assert "quiet" not in fitted.casefold()


def test_english_stem_and_transliteration_collisions_stay() -> None:
    car = "The car is outside."
    assert (
        POLICY.fit(
            car,
            pending=(("note", "care"),),
            chat_type="supergroup",
            hold=en.MEMORY_PENDING_GROUP_REPLY,
        )
        == car
    )
    news = "A new ending still works."
    assert (
        POLICY.fit(
            news,
            pending=(("topic", "news"),),
            chat_type="group",
            hold=en.MEMORY_PENDING_GROUP_REPLY,
        )
        == news
    )
    kit = "The kit is on the table."
    assert (
        POLICY.fit(
            kit,
            pending=(("pet", "кіт"),),
            chat_type="supergroup",
            hold=en.MEMORY_PENDING_GROUP_REPLY,
        )
        == kit
    )
    port = "The port is closed."
    assert (
        POLICY.fit(
            port,
            pending=(("place", "порт"),),
            chat_type="group",
            hold=en.MEMORY_PENDING_GROUP_REPLY,
        )
        == port
    )


def test_short_english_plural_is_rewritten() -> None:
    fitted = POLICY.fit(
        "Two cats.",
        pending=(("pet", "cat"),),
        chat_type="supergroup",
        hold=en.MEMORY_PENDING_GROUP_REPLY,
    )
    assert fitted == en.MEMORY_PENDING_GROUP_REPLY
    assert "cat" not in fitted.casefold()


def test_inflected_cross_script_name_is_rewritten() -> None:
    fitted = POLICY.fit(
        "Хай зветься Бузком.",
        pending=(("name", "Buzko"),),
        chat_type="supergroup",
        hold=en.MEMORY_PENDING_GROUP_REPLY,
    )
    assert fitted == en.MEMORY_PENDING_GROUP_REPLY
    assert "Бузк" not in fitted


def test_ukrainian_case_and_short_names_are_rewritten() -> None:
    cases = (
        (("name", "Софія"), "Передай Софії."),
        (("name", "Ольга"), "Передай Ользі."),
        (("place", "Київ"), "Зустрінемось у Києві."),
        (("name", "Ян"), "Хай зветься Яном."),
        (("name", "Іра"), "Ira is here."),
        (("name", "Оля"), "Olya is here."),
        (("name", "Юля"), "Yulia is here."),
    )
    for pending, reply in cases:
        fitted = POLICY.fit(
            reply,
            pending=(pending,),
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        assert fitted == uk.MEMORY_PENDING_GROUP_REPLY


def test_future_ukrainian_saved_claim_is_rewritten() -> None:
    fitted = POLICY.fit(
        "Запамʼятаю.",
        pending=_pending_ua(),
        chat_type="supergroup",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert fitted == uk.MEMORY_PENDING_GROUP_REPLY


def test_diminutive_stems_do_not_rewrite_unrelated_replies() -> None:
    sun = "Яке сонечко."
    assert (
        POLICY.fit(
            sun,
            pending=(("note", "сон"),),
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == sun
    )
    guy = "Той хлопець пішов."
    assert (
        POLICY.fit(
            guy,
            pending=(("note", "хлоп"),),
            chat_type="group",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == guy
    )


def test_two_letter_function_words_do_not_rewrite() -> None:
    reply = "Гаразд, та хай ця серія полежить."
    assert (
        POLICY.fit(
            reply,
            pending=(("note", "та ця кава"),),
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == reply
    )
    english = "I am ready to go."
    assert (
        POLICY.fit(
            english,
            pending=(("note", "am go"),),
            chat_type="group",
            hold=en.MEMORY_PENDING_GROUP_REPLY,
        )
        == english
    )


def test_cross_script_collisions_and_blocked_plurals_stay() -> None:
    cases = (
        (("place", "море"), "Tell me more."),
        (("note", "біг"), "A big ending."),
        (("place", "хата"), "The hat is ready."),
        (("food", "сир"), "Yes, sir."),
        (("note", "оригінал"), "The original ending."),
        (("pet", "кіт"), "Two kits."),
        (("place", "порт"), "Two ports."),
        (("note", "сон"), "Her sons arrived."),
    )
    for pending, reply in cases:
        assert (
            POLICY.fit(
                reply,
                pending=(pending,),
                chat_type="supergroup",
                hold=en.MEMORY_PENDING_GROUP_REPLY,
            )
            == reply
        )


def test_third_person_remember_claim_stays() -> None:
    reply = "Вона запамʼятає цю серію."
    assert (
        POLICY.fit(
            reply,
            pending=_pending_ua(),
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == reply
    )


def test_latin_diminutive_root_is_rewritten() -> None:
    fitted = POLICY.fit(
        "Maybe named drakon.",
        pending=(("toy", "дракончик"),),
        chat_type="supergroup",
        hold=en.MEMORY_PENDING_GROUP_REPLY,
    )
    assert fitted == en.MEMORY_PENDING_GROUP_REPLY
    assert "drakon" not in fitted.casefold()


def test_long_ukrainian_names_match_common_latin_spellings() -> None:
    cases = (
        (("name", "Настя"), "Nastya is here."),
        (("name", "Євген"), "Yevhen is here."),
        (("name", "Марія"), "Mariya is here."),
        (("name", "Ольга"), "Olga is here."),
        (("name", "Софія"), "Sofiya is here."),
    )
    for pending, reply in cases:
        fitted = POLICY.fit(
            reply,
            pending=(pending,),
            chat_type="supergroup",
            hold=en.MEMORY_PENDING_GROUP_REPLY,
        )
        assert fitted == en.MEMORY_PENDING_GROUP_REPLY


def test_short_latin_names_match_ukrainian_inflections() -> None:
    cases = (
        (("name", "Olya"), "Передай Олі."),
        (("name", "Ira"), "Зустріла Іру."),
        (("name", "Ira"), "Передай Ірі."),
    )
    for pending, reply in cases:
        fitted = POLICY.fit(
            reply,
            pending=(pending,),
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        assert fitted == uk.MEMORY_PENDING_GROUP_REPLY


def test_ukrainian_vocatives_and_iotated_diminutives_are_rewritten() -> None:
    vocative = POLICY.fit(
        "Маріє, слухай.",
        pending=(("name", "Марія"),),
        chat_type="supergroup",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert vocative == uk.MEMORY_PENDING_GROUP_REPLY
    assert "Марі" not in vocative
    oleh = POLICY.fit(
        "Олеже, слухай.",
        pending=(("name", "Олег"),),
        chat_type="group",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert oleh == uk.MEMORY_PENDING_GROUP_REPLY
    cat = POLICY.fit(
        "Милий котик.",
        pending=(("pet", "кіт"),),
        chat_type="supergroup",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert cat == uk.MEMORY_PENDING_GROUP_REPLY
    assert "котик" not in cat


def test_grouped_digits_are_rewritten() -> None:
    fitted = POLICY.fit(
        "Номер 000-111-22-23.",
        pending=(("note", "0001112223"),),
        chat_type="supergroup",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert fitted == uk.MEMORY_PENDING_GROUP_REPLY
    assert "000" not in fitted
    reverse = POLICY.fit(
        "Номер 0001112223.",
        pending=(("note", "000-111-22-23"),),
        chat_type="group",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert reverse == uk.MEMORY_PENDING_GROUP_REPLY
    national = POLICY.fit(
        "Номер 0001112223.",
        pending=(("note", "9990001112223"),),
        chat_type="supergroup",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert national == uk.MEMORY_PENDING_GROUP_REPLY
    compact = POLICY.fit(
        "Код 1234.",
        pending=(("note", "12-34"),),
        chat_type="group",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert compact == uk.MEMORY_PENDING_GROUP_REPLY
    assert "1234" not in compact
    split = "Серія 00011 і 12223."
    assert (
        POLICY.fit(
            split,
            pending=(("note", "0001112223"),),
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == split
    )
    regrouped = POLICY.fit(
        "Номер 000-111-22-23.",
        pending=(("note", "0001112223 і 2026"),),
        chat_type="group",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert regrouped == uk.MEMORY_PENDING_GROUP_REPLY
    national_with_year = POLICY.fit(
        "Номер 0001112223, серія 2026.",
        pending=(("note", "9990001112223"),),
        chat_type="supergroup",
        hold=uk.MEMORY_PENDING_GROUP_REPLY,
    )
    assert national_with_year == uk.MEMORY_PENDING_GROUP_REPLY
    unrelated_digits = "Серія 000 і 111."
    assert (
        POLICY.fit(
            unrelated_digits,
            pending=(("note", "9990001112223"),),
            chat_type="group",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == unrelated_digits
    )
    for reply in (
        "Номер 000,111,22,23.",
        "Номер 000/111/22/23.",
        "Номер 000_111_22_23.",
        "Номер 000-111-22-23 2026.",
        "Номер (000) 111-22-23.",
        "Код 1234 5678.",
        "ID 1234-5678-9012.",
    ):
        pending_value = "0001112223"
        if "1234 5678" in reply:
            pending_value = "12345678"
        elif "1234-5678-9012" in reply:
            pending_value = "123456789012"
        fitted = POLICY.fit(
            reply,
            pending=(("note", pending_value),),
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        assert fitted == uk.MEMORY_PENDING_GROUP_REPLY
    paren_short = POLICY.fit(
        "Call (555) 1234.",
        pending=(("note", "5551234"),),
        chat_type="group",
        hold=en.MEMORY_PENDING_GROUP_REPLY,
    )
    assert paren_short == en.MEMORY_PENDING_GROUP_REPLY


def test_vocative_matches_inflected_and_latin_names() -> None:
    cases = (
        (("name", "Олега"), "Олеже, слухай."),
        (("name", "Oleg"), "Олеже, слухай."),
        (("name", "друга"), "Друже, тихо."),
    )
    for pending, reply in cases:
        fitted = POLICY.fit(
            reply,
            pending=(pending,),
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        assert fitted == uk.MEMORY_PENDING_GROUP_REPLY


def test_vocative_and_cross_script_false_positives_stay() -> None:
    comparative = "Це важче."
    assert (
        POLICY.fit(
            comparative,
            pending=(("note", "важкий"),),
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == comparative
    )
    verb = "Може, пізніше."
    assert (
        POLICY.fit(
            verb,
            pending=(("note", "мог"),),
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == verb
    )
    ola = "The ola is ready."
    assert (
        POLICY.fit(
            ola,
            pending=(("name", "Оля"),),
            chat_type="supergroup",
            hold=en.MEMORY_PENDING_GROUP_REPLY,
        )
        == ola
    )
    los = "The los is here."
    assert (
        POLICY.fit(
            los,
            pending=(("note", "ліс"),),
            chat_type="group",
            hold=en.MEMORY_PENDING_GROUP_REPLY,
        )
        == los
    )


def test_future_and_mid_sentence_save_claims_are_rewritten() -> None:
    for reply, hold in (
        ("Збережу.", uk.MEMORY_PENDING_GROUP_REPLY),
        ("I'll save it.", en.MEMORY_PENDING_GROUP_REPLY),
        ("Okay, saved.", en.MEMORY_PENDING_GROUP_REPLY),
    ):
        fitted = POLICY.fit(
            reply,
            pending=_pending_ua() if hold == uk.MEMORY_PENDING_GROUP_REPLY else _pending_en(),
            chat_type="supergroup",
            hold=hold,
        )
        assert fitted == hold


def test_function_words_from_a_pending_fact_do_not_rewrite() -> None:
    reply = "Гаразд, хай поки полежить. Поговоримо про аніме."
    assert (
        POLICY.fit(
            reply,
            pending=(("note", "мій напій поки про чай"),),
            chat_type="supergroup",
            hold=uk.MEMORY_PENDING_GROUP_REPLY,
        )
        == reply
    )
    english = "The quiet ending still works."
    assert (
        POLICY.fit(
            english,
            pending=(("note", "the and for"),),
            chat_type="group",
            hold=en.MEMORY_PENDING_GROUP_REPLY,
        )
        == english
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


class _Sink:
    def __init__(self, inner: Message) -> None:
        self._inner = inner
        self.replies: list[str] = []
        self.answers: list[str] = []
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


class _Bot:
    def __init__(self) -> None:
        self.dms: list[tuple[int, str]] = []
        self.group_sends: list[tuple[int, str]] = []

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

    async def send_sticker(self, *_args, **_kwargs):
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
    assert bot.dms == [(7, f"Зберегти це?\n{UA_KEY}: {UA_VALUE}")]
    memory.group_confirmation_notice.assert_not_called()
