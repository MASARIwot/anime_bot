from __future__ import annotations

from datetime import datetime, timedelta, timezone

from yuko.domain.discussion import (
    is_chatter,
    is_important_discussion,
    split_discussions,
)
from yuko.domain.group_talk import GroupTalkMemoryPolicy, is_group_talk_chatter
from yuko.domain.memory import Message


def _msg(
    content: str,
    *,
    message_id: int = 1,
    user_id: int = 7,
    minutes: int = 0,
    role: str = "user",
) -> Message:
    return Message(
        id=message_id,
        chat_id=-10,
        thread_id=0,
        user_id=user_id,
        role=role,
        content=content,
        telegram_message_id=message_id,
        embedding=None,
        created_at=datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc) + timedelta(minutes=minutes),
    )


def test_ukrainian_greetings_and_acks_are_chatter() -> None:
    assert is_chatter("привіт")
    assert is_chatter("Дякую!")
    assert is_chatter("ок")
    assert is_chatter("[photo]")
    assert not is_chatter("Фрірен дуже спокійна, мені зайшов темп")
    assert not is_chatter("[photo] це ж офіційний арт Фрірен?")


def test_important_discussion_needs_substance_not_hellos() -> None:
    greetings = [_msg("привіт", message_id=index) for index in range(1, 8)]
    talk = [
        _msg("Давайте глянемо Фрірен увечері", message_id=1, user_id=7),
        _msg("Так, якраз друга серія про іспит", message_id=2, user_id=8),
        _msg("Мені зайшов темп і музика", message_id=3, user_id=7),
        _msg("Юко, що порадиш після неї?", message_id=4, user_id=8),
        _msg("Можу підказати спокійніше фентезі", message_id=5, user_id=1, role="assistant"),
    ]
    assert is_important_discussion(greetings) is False
    assert is_important_discussion(talk) is True


def test_idle_gap_splits_two_discussions() -> None:
    rows = [
        _msg("Перша розмова про каву", message_id=1, minutes=0),
        _msg("Матча сьогодні гірка", message_id=2, minutes=1),
        _msg("Інша тема вже про аніме", message_id=3, minutes=20),
        _msg("Так, Фрірен після кави", message_id=4, minutes=21),
    ]
    segments = split_discussions(rows)
    assert len(segments) == 2
    assert [row.id for row in segments[0]] == [1, 2]
    assert [row.id for row in segments[1]] == [3, 4]


def test_group_talk_policy_needs_yuko_and_substance() -> None:
    policy = GroupTalkMemoryPolicy()
    talk_with_yuko = [
        _msg("Юко, давайте глянемо Фрірен увечері", message_id=1, user_id=7),
        _msg("Так, якраз друга серія про іспит", message_id=2, user_id=8),
        _msg("Мені зайшов темп і музика", message_id=3, user_id=7),
        _msg("Юко, що порадиш після неї?", message_id=4, user_id=8),
        _msg("Можу підказати спокійніше фентезі", message_id=5, user_id=1, role="assistant"),
    ]
    talk_without_yuko = [
        _msg("Давайте глянемо Фрірен увечері", message_id=1, user_id=7),
        _msg("Так, якраз друга серія про іспит", message_id=2, user_id=8),
        _msg("Мені зайшов темп і музика", message_id=3, user_id=7),
        _msg("Потім візьмемо щось тепле", message_id=4, user_id=8),
    ]
    greetings = [_msg("Юко, привіт", message_id=index) for index in range(1, 8)]
    assert is_group_talk_chatter("Юко, привіт")
    assert policy.is_memorable(talk_with_yuko, chat_id=-10) is True
    assert policy.is_memorable(talk_without_yuko, chat_id=-10) is False
    assert policy.is_memorable(talk_with_yuko, chat_id=7) is False
    assert policy.is_memorable(greetings, chat_id=-10) is False
