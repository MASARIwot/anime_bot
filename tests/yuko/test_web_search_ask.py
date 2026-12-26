"""Direct search asks must run web search and ground the reply."""

from __future__ import annotations

import pytest

from tests.yuko.fakes import (
    FakeAnime,
    FakeIntent,
    FakePollClient,
    FakePollDrafter,
    FakeReply,
    FakeSteam,
    FakeWeb,
)
from tests.yuko.helpers import build_turns, turn
from yuko.domain.turn import ReplyDraft
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.gate import decide
from yuko.services.polls import PollService
from yuko.services.web_ask import (
    contentful_search_query,
    extract_anime_title_find_query,
    looks_like_anime_title_find,
    looks_like_current_info_ask,
    looks_like_search_ask,
    topic_from_recent_user_lines,
)


def test_search_ask_helpers_ukrainian_follow_up() -> None:
    assert looks_like_search_ask("Погугли")
    assert looks_like_search_ask("Юко, погугли пружини під пірамідами")
    assert looks_like_search_ask("google pyramid springs")
    assert not looks_like_search_ask("research methods in archaeology")
    assert looks_like_search_ask("Юко знайди Фрірен Аніме")
    assert looks_like_anime_title_find("Юко знайди Фрірен Аніме")
    assert looks_like_anime_title_find("знайди Фрірен аніме")
    assert looks_like_anime_title_find("find Frieren anime")
    assert looks_like_anime_title_find("find Frieren anime?")
    assert looks_like_anime_title_find("find the Frieren anime")
    assert looks_like_anime_title_find("[Forwarded from Olya] Юко знайди Фрірен Аніме")
    assert looks_like_anime_title_find("знайди аніме Сага про Вінланд")
    assert looks_like_anime_title_find("знайди аніме Форма голосу")
    assert looks_like_anime_title_find("find Sword Art Online anime")
    assert looks_like_anime_title_find("find anime Sword Art Online")
    assert looks_like_anime_title_find("знайди аніме Sword Art Online")
    assert looks_like_anime_title_find("find Frieren anime today")
    assert looks_like_anime_title_find("знайди аніме Фрірен сьогодні")
    assert looks_like_anime_title_find("find anime Today's Menu")
    assert looks_like_anime_title_find("find anime Sword Art Online Alicization")
    assert looks_like_anime_title_find("знайди аніме Phantasy Star Online 2")
    assert looks_like_anime_title_find("find anime Phantasy Star Online")
    assert looks_like_anime_title_find("find Destiny Unchain Online anime")
    assert looks_like_anime_title_find(
        "find Destiny Unchain Online: How I Became the Crimson Devil anime"
    )
    assert looks_like_anime_title_find("find today Frieren anime")
    assert looks_like_anime_title_find("знайди сьогодні аніме Фрірен")
    assert extract_anime_title_find_query("Юко знайди Фрірен Аніме") == "Фрірен"
    assert extract_anime_title_find_query("find Frieren anime today") == "Frieren"
    assert extract_anime_title_find_query("find today Frieren anime") == "Frieren"
    assert extract_anime_title_find_query("знайди аніме Фрірен вихідні") == "Фрірен"
    assert extract_anime_title_find_query("find the Frieren anime") == "Frieren"
    assert (
        extract_anime_title_find_query("[Forwarded from Olya] Юко знайди Фрірен Аніме")
        == "Фрірен"
    )
    assert not looks_like_anime_title_find("знайди Фрірен")
    assert not looks_like_anime_title_find("знайди інформацію про каву")
    assert not looks_like_anime_title_find("Юко, погугли Фрірен Аніме")
    assert not looks_like_anime_title_find("пошукай Фрірен Аніме")
    assert not looks_like_anime_title_find("знайди аніме")
    assert not looks_like_anime_title_find("розкажи про Фрірен")
    assert not looks_like_anime_title_find("Юко, знайди новини про аніме Фрірен")
    assert not looks_like_anime_title_find("знайди де подивитися аніме Фрірен онлайн")
    assert not looks_like_anime_title_find("знайди аніме схожі на Фрірен")
    assert not looks_like_anime_title_find("знайди інформацію про аніме Фрірен")
    assert not looks_like_anime_title_find("знайди аніме на вечір")
    assert not looks_like_anime_title_find("знайди аніме жанру фентезі")
    assert not looks_like_anime_title_find("знайди аніме що зараз виходить")
    assert not looks_like_anime_title_find("find anime currently airing")
    assert not looks_like_anime_title_find("find Frieren anime online")
    assert not looks_like_anime_title_find("where to find Frieren anime")
    assert not looks_like_anime_title_find("знайди де знайти аніме Фрірен")
    assert not looks_like_anime_title_find("знайди дивитись аніме Фрірен")
    assert not looks_like_anime_title_find("знайди дивіться аніме Фрірен")
    assert not looks_like_anime_title_find("знайди аніме на вихідні")
    assert not looks_like_anime_title_find("знайди аніме на сьогодні")
    assert not looks_like_anime_title_find("find anime for the weekend")
    assert not looks_like_anime_title_find("find anime this weekend")
    assert not looks_like_anime_title_find("знайди аніме на цих вихідних")
    assert not looks_like_anime_title_find("find anime Frieren online")
    assert not looks_like_anime_title_find("find Attack on Titan anime online")
    assert not looks_like_anime_title_find("find anime Attack on Titan online")
    assert not looks_like_anime_title_find("find anime online")
    assert not looks_like_anime_title_find("find Frieren anime online now")
    assert not looks_like_anime_title_find("find Sword Art Online anime online")
    assert not looks_like_anime_title_find("find anime today")
    assert not looks_like_anime_title_find("знайди аніме сьогодні")
    assert not looks_like_anime_title_find("find anime today now")
    assert not looks_like_anime_title_find("find anime weekend evening")
    assert not looks_like_anime_title_find("знайди аніме сьогодні ввечері")
    assert not looks_like_anime_title_find("find anime now")
    assert not looks_like_anime_title_find("find Frieren anime online free")
    assert not looks_like_anime_title_find("find Attack on Titan anime online free")
    assert not looks_like_anime_title_find("find anime Sword Art Online online free")
    assert not looks_like_anime_title_find("find Frieren anime online dubbed")
    assert not looks_like_anime_title_find("find Frieren anime online with subs")
    assert not looks_like_anime_title_find("find Attack on Titan anime online in english")
    assert not looks_like_anime_title_find(
        "find Destiny Unchain Online anime online dubbed"
    )
    assert contentful_search_query("Погугли") == ""
    assert contentful_search_query("Юко, погугли пружини під пірамідами") == "пружини під пірамідами"
    assert looks_like_current_info_ask("останні відкриття про піраміди")
    assert looks_like_current_info_ask("хто виграв Steam Awards 2026?")
    assert looks_like_current_info_ask("чи Elden Ring взяв голосування Steam?")
    topic = topic_from_recent_user_lines(
        [
            "Погугли",
            "Може їй накинути щоб про конспірологію знала",
            "пружини під пірамідами і останні відкриття?",
        ],
        current_text="Погугли",
    )
    assert "пірамід" in topic
    assert "погугли" not in topic


def test_bare_pogugly_opens_group_gate() -> None:
    decision = decide(turn(text="Погугли"))
    assert decision.should_reply is True
    assert decision.reason == "keyword"


@pytest.mark.asyncio
async def test_named_search_ask_runs_web_search(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="Зараз гляну.", language="uk")),
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, погугли пружини під пірамідами")
    )
    assert result.kind == "reply"
    assert web.context_calls == ["пружини під пірамідами"]
    assert "Live web results" in reply.last_user_text
    assert "unverified claims" in reply.last_user_text
    assert "only say you searched" in reply.last_system


@pytest.mark.asyncio
async def test_classifier_web_search_without_query_still_searches(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="web_search", query=None),
        reply=FakeReply(ReplyDraft(text="Дивлюсь джерела.", language="uk")),
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, погугли Mezha DDR5 news")
    )
    assert result.kind == "reply"
    assert web.context_calls
    assert "mezha ddr5" in web.context_calls[0]
    assert "Live web results" in reply.last_user_text


@pytest.mark.asyncio
async def test_follow_up_pogugly_searches_recent_pyramid_topic(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Habib")
    await users.upsert(user_id=8, first_name="Oleksandr")
    messages = PostgresMessageRepository(sessions)
    await messages.add(
        chat_id=-100,
        thread_id=0,
        user_id=7,
        role="user",
        content="пружини під пірамідами і останні відкриття?",
        telegram_message_id=1,
    )
    await messages.add(
        chat_id=-100,
        thread_id=0,
        user_id=8,
        role="user",
        content="Може їй накинути щоб про конспірологію знала",
        telegram_message_id=2,
    )
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="web_search", query=None),
        reply=FakeReply(
            ReplyDraft(
                text="Пошукала: чітких новин, що підтверджують пружини, немає.",
                language="uk",
            )
        ),
        web=web,
    )
    result = await turns.handle(
        turn(
            user_id=8,
            display_name="Oleksandr",
            text="Юко, Погугли",
            telegram_message_id=3,
        )
    )
    assert result.kind == "reply"
    assert web.context_calls
    assert "пірамід" in web.context_calls[0]
    assert "Live web results" in reply.last_user_text
    assert "conspiracy" in reply.last_user_text


@pytest.mark.asyncio
async def test_current_info_ask_runs_web_search_when_classifier_misses(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Habib")
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="Глянула відкриті джерела.", language="uk")),
        web=web,
    )
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="Юко, які останні відкриття про пружини під пірамідами?",
        )
    )
    assert result.kind == "reply"
    assert web.context_calls
    assert "пірамід" in web.context_calls[0]
    assert "Live web results" in reply.last_user_text


@pytest.mark.asyncio
async def test_empty_search_results_stay_in_the_reply_prompt(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    web = FakeWeb(miss=True)
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="Чітких підтверджень не знайшла.", language="uk")),
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, погугли хвильова зброя пірамід")
    )
    assert result.kind == "reply"
    assert web.context_calls
    assert "found no clear results" in reply.last_user_text
    assert "unconfirmed" in reply.last_user_text


@pytest.mark.asyncio
async def test_bare_search_ask_without_topic_does_not_claim_a_search(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="web_search", query=None),
        reply=FakeReply(ReplyDraft(text="Що саме погуглити?", language="uk")),
        web=web,
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="Юко, погугли"))
    assert result.kind == "reply"
    assert web.context_calls == []
    assert "Do not claim you searched" in reply.last_user_text
    assert "Live web results" not in reply.last_user_text


@pytest.mark.asyncio
async def test_named_anime_title_find_uses_anime_lookup(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_search", query="Frieren"),
        reply=FakeReply(ReplyDraft(text="Фрірен — мандрівка після пригоди.", language="uk")),
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко знайди Фрірен Аніме")
    )
    assert result.kind == "reply"
    assert anime.search_calls == ["Frieren"]
    assert web.context_calls == []
    assert "Live anime data" in reply.last_user_text
    assert "Live web results" not in reply.last_user_text


@pytest.mark.asyncio
async def test_english_question_title_find_uses_anime_lookup(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Olya")
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_search", query="Frieren"),
        reply=FakeReply(ReplyDraft(text="Frieren is a quiet journey.", language="en")),
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="find Frieren anime?",
            language_code="en",
        )
    )
    assert result.kind == "reply"
    assert anime.search_calls == ["Frieren"]
    assert web.context_calls == []
    assert "Live anime data" in reply.last_user_text


@pytest.mark.asyncio
async def test_forwarded_title_find_strips_the_forward_label(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_search", query="Frieren"),
        reply=FakeReply(ReplyDraft(text="Ось картка Фрірен.", language="uk")),
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="Юко знайди Фрірен Аніме",
            forward_label="Forwarded from Olya",
        )
    )
    assert result.kind == "reply"
    assert anime.search_calls == ["Frieren"]
    assert web.context_calls == []
    assert "Live anime data" in reply.last_user_text


@pytest.mark.asyncio
async def test_named_anime_title_find_stays_on_web_when_classifier_says_web(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="web_search", query="Фрірен аніме"),
        reply=FakeReply(ReplyDraft(text="Шукаю джерела про Фрірен.", language="uk")),
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко знайди Фрірен Аніме")
    )
    assert result.kind == "reply"
    assert anime.search_calls == []
    assert web.context_calls
    assert "Live web results" in reply.last_user_text
    assert "Live anime data" not in reply.last_user_text


@pytest.mark.asyncio
async def test_english_title_find_without_classifier_query_falls_back_to_web(
    sessions,
) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Olya")
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_search", query=None),
        reply=FakeReply(ReplyDraft(text="Looking up Frieren.", language="en")),
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="find Frieren anime",
            language_code="en",
        )
    )
    assert result.kind == "reply"
    assert anime.search_calls == []
    assert web.context_calls
    assert "Live web results" in reply.last_user_text
    assert "Live anime data" not in reply.last_user_text


@pytest.mark.asyncio
async def test_anime_title_find_catalog_miss_falls_back_to_web(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime(miss=True)
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_search", query="Frieren"),
        reply=FakeReply(ReplyDraft(text="Шукаю джерела про Фрірен.", language="uk")),
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко знайди Фрірен Аніме")
    )
    assert result.kind == "reply"
    assert anime.search_calls == ["Frieren"]
    assert web.context_calls
    assert "Live web results" in reply.last_user_text
    assert "Live anime data" not in reply.last_user_text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "Юко, знайди хороше аніме",
        "Юко, знайди аніме українською",
        "Юко, знайди аніме фентезі",
        "Юко, знайди аніме для вечора",
        "find good anime",
    ],
)
async def test_generic_anime_find_stays_on_web_search(sessions, text: str) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="web_search", query="good anime"),
        reply=FakeReply(ReplyDraft(text="Шукаю джерела.", language="uk")),
        anime=anime,
        web=web,
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text=text))
    assert result.kind == "reply"
    assert web.context_calls
    assert anime.search_calls == []
    assert "Live web results" in reply.last_user_text
    assert "Live anime data" not in reply.last_user_text


@pytest.mark.asyncio
async def test_general_find_ask_stays_on_web_search(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="web_search", query="кава"),
        reply=FakeReply(ReplyDraft(text="Кава — напій із зерен.", language="uk")),
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, знайди інформацію про каву")
    )
    assert result.kind == "reply"
    assert web.context_calls
    assert "кав" in web.context_calls[0]
    assert anime.search_calls == []
    assert "Live web results" in reply.last_user_text
    assert "Live anime data" not in reply.last_user_text


@pytest.mark.asyncio
async def test_pogugly_anime_title_stays_on_web_search(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_search", query="Frieren"),
        reply=FakeReply(ReplyDraft(text="Шукаю джерела про Фрірен.", language="uk")),
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, погугли Фрірен Аніме")
    )
    assert result.kind == "reply"
    assert web.context_calls
    assert anime.search_calls == []
    assert "Live web results" in reply.last_user_text


@pytest.mark.asyncio
async def test_bare_title_find_without_anime_word_stays_on_web_search(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_search", query="Frieren"),
        reply=FakeReply(ReplyDraft(text="Шукаю джерела.", language="uk")),
        anime=anime,
        web=web,
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="Юко, знайди Фрірен"))
    assert result.kind == "reply"
    assert web.context_calls
    assert anime.search_calls == []
    assert "Live web results" in reply.last_user_text


@pytest.mark.asyncio
async def test_titleless_anime_find_stays_on_web_search(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_search", query="аніме"),
        reply=FakeReply(ReplyDraft(text="Шукаю джерела.", language="uk")),
        anime=anime,
        web=web,
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="Юко, знайди аніме"))
    assert result.kind == "reply"
    assert web.context_calls
    assert anime.search_calls == []
    assert "Live web results" in reply.last_user_text


@pytest.mark.asyncio
async def test_steam_find_ask_still_uses_steam_lookup(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    steam = FakeSteam()
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="steam_search", query="Hades"),
        reply=FakeReply(ReplyDraft(text="Hades — роглайк про втечу з Аїду.", language="uk")),
        steam=steam,
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, знайди Hades у стімі")
    )
    assert result.kind == "reply"
    assert steam.calls == ["Hades"]
    assert anime.search_calls == []
    assert web.context_calls == []
    assert "Живі дані Steam" in reply.last_user_text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "Юко, знайди новини про аніме Фрірен",
        "Юко, знайди де подивитися аніме Фрірен онлайн",
        "Юко, знайди аніме схожі на Фрірен",
        "find Frieren anime online",
        "where to find Frieren anime",
        "знайди дивитись аніме Фрірен",
        "знайди аніме на вихідні",
        "find anime this weekend",
        "find anime Frieren online",
        "find Attack on Titan anime online",
        "find anime online",
        "find Sword Art Online anime online",
        "find Frieren anime online free",
        "find Frieren anime online dubbed",
        "find Attack on Titan anime online in english",
        "find Destiny Unchain Online anime online dubbed",
    ],
)
async def test_broader_anime_find_asks_stay_on_web_search(sessions, text: str) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="web_search", query="Frieren"),
        reply=FakeReply(ReplyDraft(text="Шукаю джерела.", language="uk")),
        anime=anime,
        web=web,
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text=text))
    assert result.kind == "reply"
    assert web.context_calls
    assert anime.search_calls == []
    assert "Live web results" in reply.last_user_text
    assert "Live anime data" not in reply.last_user_text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "query"),
    [
        ("Юко, знайди аніме Сага про Вінланд", "Сага про Вінланд"),
        ("Юко, знайди аніме Форма голосу", "Форма голосу"),
        ("find Sword Art Online anime", "Sword Art Online"),
        ("find anime Sword Art Online", "Sword Art Online"),
        ("find Frieren anime today", "Frieren"),
        ("find anime Today's Menu", "Today s Menu"),
        ("find anime Sword Art Online Alicization", "Sword Art Online Alicization"),
        ("знайди аніме Phantasy Star Online 2", "Phantasy Star Online 2"),
        ("find anime Phantasy Star Online", "Phantasy Star Online"),
        ("find Destiny Unchain Online anime", "Destiny Unchain Online"),
        (
            "find Destiny Unchain Online: How I Became the Crimson Devil anime",
            "Destiny Unchain Online How I Became Crimson Devil",
        ),
        ("find today Frieren anime", "Frieren"),
    ],
)
async def test_title_words_that_look_like_requests_still_use_lookup(
    sessions, text: str, query: str
) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_search", query=query),
        reply=FakeReply(ReplyDraft(text="Ось картка.", language="uk")),
        anime=anime,
        web=web,
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text=text))
    assert result.kind == "reply"
    assert anime.search_calls == [query]
    assert web.context_calls == []
    assert "Live anime data" in reply.last_user_text
    assert "Live web results" not in reply.last_user_text


@pytest.mark.asyncio
async def test_watch_intent_is_not_overridden_by_anime_title_find(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="watch_create", query="Frieren"),
        reply=FakeReply(ReplyDraft(text="Картка не потрібна.", language="uk")),
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, знайди аніме Фрірен")
    )
    assert result.kind == "reply"
    assert reply.calls == 0
    assert anime.search_calls == []
    assert web.context_calls == []
    assert "present" not in result.steps


@pytest.mark.asyncio
async def test_poll_ask_is_not_overridden_by_anime_title_find(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    pending = PostgresPendingActionRepository(sessions)
    messages = PostgresMessageRepository(sessions)
    moderation = PostgresModerationRepository(sessions)
    await moderation.seed_defaults_if_empty()
    polls = PollService(pending, messages, FakePollDrafter(), client=FakePollClient())
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="poll_create", query="Frieren"),
        reply=FakeReply(ReplyDraft(text="Ось картка.", language="uk")),
        anime=anime,
        web=web,
    )
    turns._polls = polls
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, знайди аніме Фрірен")
    )
    assert result.kind == "poll"
    assert anime.search_calls == []
    assert web.context_calls == []
    assert reply.calls == 0
