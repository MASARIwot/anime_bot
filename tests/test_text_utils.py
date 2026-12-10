from types import SimpleNamespace

from agent.text_utils import wants_media_analysis


def make_message(text=None, photo=None, reply_to_message=None, document=None):
    return SimpleNamespace(
        text=text,
        caption=None,
        photo=photo,
        video=None,
        animation=None,
        document=document,
        reply_to_message=reply_to_message,
    )


def test_wants_media_analysis_true_for_own_photo_with_question_caption():
    message = make_message(photo=["file_id"])
    assert wants_media_analysis("yuko what is on photo", message)


def test_wants_media_analysis_false_for_own_photo_with_name_only_caption():
    message = make_message(photo=["file_id"])
    assert not wants_media_analysis("yuko", message)


def test_wants_media_analysis_true_for_reply_to_photo_with_question():
    replied = make_message(photo=["file_id"])
    message = make_message(reply_to_message=replied)
    assert wants_media_analysis("what is this", message)


def test_wants_media_analysis_false_without_any_media():
    message = make_message()
    assert not wants_media_analysis("what is on photo", message)
