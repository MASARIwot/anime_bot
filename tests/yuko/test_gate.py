from __future__ import annotations

from datetime import datetime, timedelta

from yuko.domain.addressing import YUKO
from yuko.domain.replied import RepliedBotMessage
from yuko.domain.turn import Mention, TurnRequest
from yuko.services.gate import (
    ReplyClock,
    addresses_bot,
    decide,
    is_moderation_tag_request,
    looks_like_clear_report,
    reply_has_visual_media,
)
from yuko.services.moderation import matches_blocklist
from yuko.services.stickers import StickerCatalog
from yuko.telegram.presenters.escaping import escape_html, prepared_text


def _request(**overrides) -> TurnRequest:
    base = dict(
        chat_id=-100,
        user_id=7,
        chat_type="supergroup",
        thread_id=0,
        text="просто розмова",
        bot_id=99,
        bot_username="yuko_bot",
    )
    base.update(overrides)
    return TurnRequest(**base)


def test_private_chat_always_replies() -> None:
    decision = decide(_request(chat_type="private", text="просто розмова"))
    assert decision.should_reply is True
    assert decision.reason == "private"


def test_mention_of_someone_else_does_not_open_the_gate() -> None:
    decision = decide(_request(text="привіт @olya", mentions=(Mention(username="olya"),)))
    assert decision.should_reply is False


def test_mention_of_yuko_opens_the_gate() -> None:
    decision = decide(_request(text="привіт @yuko_bot", mentions=(Mention(username="yuko_bot"),)))
    assert decision.should_reply is True
    assert decision.reason == "mention"


def test_text_mention_of_bot_id_opens_the_gate() -> None:
    decision = decide(_request(text="Юко", mentions=(Mention(user_id=99),)))
    assert decision.should_reply is True


def test_name_trigger_opens_the_gate() -> None:
    decision = decide(_request(text="youko, ти тут?"))
    assert decision.should_reply is True
    assert decision.reason == "name"


NAME_LOOKALIKES = (
    "ну ти й падлюка",
    "гадюка в траві",
    "яка ж злюка сьогодні",
    "Злюка!",
    "Йоко Оно співає",
    "yoko ono is overrated",
    "каюка всім",
    "@yuko_bot2 привіт",
    "юкон це річка",
)

NAME_CALLS = (
    "Юко, привіт",
    "юко ти тут?",
    "Привіт, Юко!",
    "Юка, глянь",
    "Юкочко, порадь щось",
    "дякую, юкочка",
    "Юко-тян, кава?",
    "YUKO help",
    "youko, ти тут?",
)


def test_name_lookalikes_are_not_a_name_call() -> None:
    for text in NAME_LOOKALIKES:
        decision = decide(_request(text=text))
        assert decision.reason not in {"name", "mention"}, text
        assert decision.name_ping is False, text
        assert addresses_bot(_request(text=text)) is False, text


def test_name_lookalikes_in_plain_chat_stay_silent() -> None:
    for text in ("гадюка в траві", "Йоко Оно співає", "юкон це річка", "каюка всім"):
        assert decide(_request(text=text)).should_reply is False, text


def test_name_and_case_forms_open_the_gate() -> None:
    for text in NAME_CALLS:
        decision = decide(_request(text=text))
        assert decision.should_reply is True, text
        assert decision.reason == "name", text
        assert decision.name_ping is True, text
        assert addresses_bot(_request(text=text)) is True, text


def test_handle_in_text_matches_only_the_whole_handle() -> None:
    assert decide(_request(text="привіт @yuko_bot")).reason == "mention"
    assert decide(_request(text="привіт @YUKO_BOT!")).reason == "mention"
    assert addresses_bot(_request(text="привіт @yuko_bot"))
    assert not addresses_bot(_request(text="привіт @yuko_bot_fan"))


def test_bot_address_matcher_strips_name_and_handle_noise() -> None:
    assert " ".join(YUKO.strip("@yuko_bot Юко спам").split()) == "спам"
    assert YUKO.strip("падлюка") == "падлюка"
    assert looks_like_clear_report("Юко, тут спам")


def test_keyword_chime_in_respects_cooldown() -> None:
    clock = ReplyClock()
    now = datetime(2026, 12, 11, 12, 0, 0)
    first = decide(_request(text="порадь аніме"), clock=clock, now=now)
    assert first.should_reply is True
    assert first.reason == "keyword"
    clock.mark(-100, now=now)
    blocked = decide(_request(text="порадь аніме"), clock=clock, now=now + timedelta(seconds=10))
    assert blocked.should_reply is False
    later = decide(_request(text="порадь аніме"), clock=clock, now=now + timedelta(seconds=46))
    assert later.should_reply is True


def test_casual_group_noise_stays_silent() -> None:
    assert decide(_request(text="anyone free for coffee later?")).should_reply is False
    assert decide(_request(text="Mushishi is such a calming show")).should_reply is False
    assert decide(_request(text="weird weather today")).should_reply is False


def test_directed_ask_without_mention_still_opens() -> None:
    decision = decide(_request(text="recommend something calm like Mushishi"))
    assert decision.should_reply is True
    assert decision.reason == "keyword"


def test_ukrainian_search_ask_opens_group_gate() -> None:
    decision = decide(_request(text="Погугли"))
    assert decision.should_reply is True
    assert decision.reason == "keyword"


def test_directed_keywords_match_whole_words_only() -> None:
    for text in (
        "newspaper on the table",
        "research methods in archaeology",
        "pollen season is awful",
        "recommendation for tonight",
        "searching for a cafe",
        "googled it already",
        "polls are fun",
    ):
        decision = decide(_request(text=text))
        assert decision.should_reply is False, text
        assert decision.reason == "silent", text

    for text, reason in (
        ("news today", "keyword"),
        ("search this", "keyword"),
        ("порадь аніме", "keyword"),
        ("що нового в іграх?", "keyword"),
        ("які новини?", "keyword"),
        ("Погугли", "keyword"),
        ("what's new in games?", "keyword"),
        ("make a poll", "poll"),
    ):
        decision = decide(_request(text=text))
        assert decision.should_reply is True, text
        assert decision.reason == reason, text


def test_catalog_browse_ask_opens_group_gate_without_name() -> None:
    # Live café 22 Dec: «Меню для геншин» matched the parser, then the group
    # gate dropped it in ~135 ms because «меню» is not a directed keyword.
    for text in (
        "Меню для геншин",
        "меню genshin",
        "меню для геншин імпакту",
        "меню примархів",
        "Зроби меню карток таро",
        "меню таро",
    ):
        decision = decide(_request(chat_id=-5530821534, chat_type="group", text=text))
        assert decision.should_reply is True, text
        assert decision.reason == "catalog", text
        assert decision.name_ping is False


def test_bare_cafe_menu_word_stays_silent_in_group() -> None:
    assert decide(_request(text="меню")).should_reply is False
    assert decide(_request(text="меню кав'ярні")).should_reply is False


def test_poll_and_button_menu_asks_open_group_gate_without_name() -> None:
    for text in (
        "Зроби опитування хто з них краще",
        "Зроби меню , з кнопочками і текстом , і фото",
    ):
        decision = decide(_request(chat_id=-5530821534, chat_type="group", text=text))
        assert decision.should_reply is True, text
        assert decision.reason == "poll", text


def test_catalog_browse_ask_ignores_keyword_cooldown() -> None:
    clock = ReplyClock()
    now = datetime(2026, 12, 22, 10, 33, 0)
    clock.mark(-5530821534, now=now)
    decision = decide(
        _request(chat_id=-5530821534, chat_type="group", text="Меню для геншин"),
        clock=clock,
        now=now + timedelta(seconds=10),
    )
    assert decision.should_reply is True
    assert decision.reason == "catalog"


def test_reply_to_bot_uses_stored_snippet() -> None:
    decision = decide(
        _request(text="а далі?", reply_to_message_id=55, reply_to_user_id=99),
        replied=RepliedBotMessage(snippet="попередня відповідь"),
        replied_to_bot_message=True,
    )
    assert decision.should_reply is True
    assert decision.reason == "reply"


def test_reply_to_another_person_stays_closed_without_other_triggers() -> None:
    decision = decide(_request(text="згоден", reply_to_message_id=12, reply_to_user_id=3))
    assert decision.should_reply is False


def test_photo_tag_skips_support_unless_clear_report() -> None:
    photo = _request(
        text="Юко це ти",
        reply_to_message_id=44,
        reply_to_user_id=8,
        media_kind="photo",
        media_bytes=b"x",
        reply_text="[photo]",
    )
    assert reply_has_visual_media(photo) is True
    assert is_moderation_tag_request(photo) is False
    assert looks_like_clear_report("Юко це спам на фото") is True
    assert looks_like_clear_report("Юко це ти") is False
    assert (
        is_moderation_tag_request(
            _request(
                text="Юко заблокуй це",
                reply_to_message_id=44,
                reply_to_user_id=8,
                media_kind="photo",
                reply_text="[photo]",
            )
        )
        is False
    )


def test_blocklist_matches_lemma_and_phrase() -> None:
    assert matches_blocklist("ти тупий сьогодні", ["тупий", "shut up"]) is True
    assert matches_blocklist("please shut up now", ["shut up"]) is True
    assert matches_blocklist("гарна кава", ["тупий", "shut up"]) is False


def test_sticker_catalog_keeps_default_moods_and_override() -> None:
    catalog = StickerCatalog.load()
    assert set(catalog.moods()) >= {
        "greeting",
        "sad",
        "shy",
        "scared",
        "kso",
        "celebrate",
        "tease",
        "confused",
        "warn-light",
    }
    assert catalog.file_id_for("greeting")
    assert catalog.file_id_for("warn-light")
    assert catalog.file_id_for("unknown-mood") is None


def test_model_text_is_escaped_before_send() -> None:
    assert escape_html("<b>hi</b> & you") == "&lt;b&gt;hi&lt;/b&gt; &amp; you"
    assert prepared_text("<script>", already_html=False) == "&lt;script&gt;"
    assert prepared_text("<b>Меню</b>", already_html=True) == "<b>Меню</b>"
