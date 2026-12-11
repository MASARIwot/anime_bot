from yuko.services.language import choose_language, detect_language
from yuko.services.turn import normalize_ingest
from yuko.domain.turn import TurnRequest


def test_language_follows_clear_conversation_then_preference() -> None:
    assert detect_language("привіт, як справи сьогодні") == "uk"
    assert detect_language("hello there, how are you today") == "en"
    assert choose_language("ok", preferred="en", language_code="uk") == "en"
    assert choose_language("ok", preferred=None, language_code="en-US") == "en"
    assert choose_language("ok", preferred=None, language_code=None) == "uk"


def test_ingest_adds_media_and_forward_markers() -> None:
    request = TurnRequest(
        chat_id=1,
        user_id=2,
        chat_type="private",
        thread_id=0,
        text="що це",
        media_marker="[photo]",
        forward_label="Forwarded from Olya",
    )
    assert normalize_ingest(request) == "[Forwarded from Olya] [photo] що це"
    empty = TurnRequest(chat_id=1, user_id=2, chat_type="private", thread_id=0, text="   ")
    assert normalize_ingest(empty) == ""
