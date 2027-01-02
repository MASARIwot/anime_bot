from __future__ import annotations

import re

import pytest

from tests.yuko.fakes import FakeAnime
from tests.yuko.helpers import build_turns, turn
from yuko.domain.turn import ReplyDraft
from yuko.services.commands import CommandService
from yuko.services.privacy import PrivacyService
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.ops import PostgresOpsRepository
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.users import PostgresUserRepository


class _TeamAnime(FakeAnime):
    def mentions_primary_team(self, text: str) -> bool:
        haystack = (text or "").casefold()
        return "melvoice" in haystack or "melodic voice" in haystack

    def catalog_query(self, query: str) -> str:
        text = query or ""
        for alias in ("Melodic Voice", "Melvoice"):
            text = re.sub(alias, " ", text, flags=re.IGNORECASE)
        return re.sub(r"\s+", " ", text).strip() or (query or "").strip()

    def is_primary_team_only(self, text: str) -> bool:
        cleaned = re.sub(r"(?i)\b(?:юко|yuko)\b", " ", text or "")
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ?!.,")
        return cleaned.casefold() in {"melvoice", "melodic voice"}

    async def team_works_snapshot(self, title_query: str | None = None) -> dict:
        self.last_team_query = title_query
        return {
            "name": "Melvoice",
            "anime_count": 2,
            "team_url": "https://mikai.me/team/melvoice",
            "recent": [
                {
                    "title": "Тестовий тайтл",
                    "title_ukrainian": "Тестовий тайтл",
                    "progress": "Melvoice (dub): 4 episodes of 12",
                    "url": "https://mikai.me/anime/11-test-title",
                    "added_at": "2026-12-14T22:46:30Z",
                }
            ],
            "unfinished": [
                {
                    "title": "Тестовий тайтл",
                    "title_ukrainian": "Тестовий тайтл",
                    "progress": "Melvoice (dub): 4 episodes of 12",
                    "url": "https://mikai.me/anime/11-test-title",
                    "added_at": "2026-12-14T22:46:30Z",
                }
            ],
            "named": None,
        }

    async def latest_team_releases(self, limit: int = 8) -> list[dict]:
        return [
            {
                "title": "Тестовий тайтл",
                "title_ukrainian": "Тестовий тайтл",
                "kind": "dub",
                "episode": 4,
                "added_at": "2026-12-14T22:46:30Z",
                "url": "https://mikai.me/anime/11-test-title",
                "team": "Melvoice",
            }
        ]

    async def latest_ukrainian_releases(self, limit: int = 8) -> list[dict]:
        return [
            {
                "title": "Інший тестовий тайтл",
                "title_ukrainian": "Інший тестовий тайтл",
                "kind": "dub",
                "episode": 2,
                "url": "https://mikai.me/anime/12-other-title",
                "team": "Other Team",
            }
        ]

    async def currently_airing(self, limit: int = 8) -> list[dict]:
        return [
            {
                "title": "Тестовий тайтл",
                "title_ukrainian": "Тестовий тайтл",
                "url": "https://mikai.me/anime/11-test-title",
                "source": "mikai",
            }
        ]

    async def search(self, query: str) -> dict | None:
        hit = await super().search(query)
        if hit is None:
            return None
        hit = dict(hit)
        hit["title"] = "Тестовий тайтл"
        hit["title_ukrainian"] = "Тестовий тайтл"
        hit["title_english"] = "Test Title"
        hit["url"] = "https://mikai.me/anime/11-test-title"
        hit["image_url"] = "https://example.test/ua.jpg"
        hit["poster_credit"] = "Poster: Poster Author, Melvoice"
        hit["source"] = "mikai"
        return hit


@pytest.mark.asyncio
async def test_latest_releases_and_link_follow_up_skip_the_reply_model(sessions) -> None:
    turns, reply, _intent, _vibe = await build_turns(sessions, anime=_TeamAnime())
    releases = await turns.handle(turn(text="Юко, останні релізи Melvoice"))
    assert "mikai_direct" in releases.steps
    assert "Останні релізи Melodic Voice" in releases.messages[0].text
    assert "4 серії" in releases.messages[0].text
    assert "14 грудня" in releases.messages[0].text
    assert 'href="https://mikai.me/anime/11-test-title"' in releases.messages[0].text
    assert releases.messages[0].html is True
    assert releases.messages[0].disable_preview is True
    assert reply.calls == 0

    link = await turns.handle(turn(text="Юко, дай посилання", telegram_message_id=11))
    assert "mikai_direct" in link.steps
    assert "https://mikai.me/anime/11-test-title" in link.messages[0].text
    assert '11-test-title"' not in link.messages[0].text
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_team_works_reply_keeps_progress_and_links(sessions) -> None:
    anime = _TeamAnime()
    turns, reply, _intent, _vibe = await build_turns(sessions, anime=anime)
    result = await turns.handle(turn(text="Юко, що озвучив Melodic Voice"))
    text = result.messages[0].text
    assert anime.last_team_query is None
    assert "Тестовий тайтл" in text
    assert "4 серії з 12" in text
    assert "4 episodes" not in text
    assert "2 тайтли" in text
    assert "14.12.2026" in text
    assert "https://mikai.me/anime/11-test-title" in text
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_ukrainian_poster_caption_keeps_credit(sessions) -> None:
    turns, reply, intent, _vibe = await build_turns(sessions, anime=_TeamAnime())
    intent.intent = "anime_search"
    intent.query = "Test Title"
    reply.draft = ReplyDraft(
        text="Test Title is a short show.",
        anime_image="Test Title",
        language="uk",
    )
    result = await turns.handle(turn(text="Юко, постер Test Title"))
    assert result.poster_caption == "Тестовий тайтл"
    assert result.poster_credit == "Постер: Poster Author, Melvoice"
    assert result.messages[0].text.startswith("Тестовий тайтл")
    assert "https://mikai.me/anime/11-test-title" in result.messages[0].text


@pytest.mark.asyncio
async def test_news_hides_a_missing_score(sessions) -> None:
    class _NoScore(FakeAnime):
        async def currently_airing(self, limit: int = 8) -> list[dict]:
            return [{"title": "Тестовий тайтл", "score": "N/A"}]

    users = PostgresUserRepository(sessions)
    commands = CommandService(
        users=users,
        privacy=PrivacyService(users),
        menu=PostgresMenuRepository(sessions),
        ops=PostgresOpsRepository(sessions),
        moderation=PostgresModerationRepository(sessions),
        anime=_NoScore(),
    )
    news = await commands.news("uk")
    assert "Тестовий тайтл" in news
    assert "N/A" not in news


@pytest.mark.asyncio
async def test_anime_follow_ups_keep_mikai_releases_over_old_context(sessions) -> None:
    facts = PostgresFactRepository(sessions)
    await facts.upsert(
        user_id=7,
        origin_chat_id=-100,
        key="weekend_plan",
        value="Ліна планує озвучити Вигаданий серіал у суботу",
        sensitivity="ordinary",
        confirmed=True,
    )
    anime = _TeamAnime()
    turns, reply, _intent, _vibe = await build_turns(sessions, anime=anime)
    reply.draft = ReplyDraft(
        text="Ліна планує озвучити Вигаданий серіал у суботу",
        language="uk",
    )

    first = await turns.handle(turn(text="Юко що там нового в аніме", telegram_message_id=21))
    assert "mikai_direct" in first.steps
    assert "Тестовий тайтл" in first.messages[0].text
    assert "https://mikai.me/anime/11-test-title" in first.messages[0].text
    assert "Останні релізи Melodic Voice" in first.messages[0].text
    assert "4 серії" in first.messages[0].text
    assert "Вигаданий серіал" not in first.messages[0].text
    assert reply.calls == 0

    news = await turns.handle(turn(text="Юко, новини аніме", telegram_message_id=24))
    assert "mikai_direct" in news.steps
    assert "Останні релізи Melodic Voice" in news.messages[0].text
    assert reply.calls == 0

    dub = await turns.handle(turn(text="А в українській озвучці ?", telegram_message_id=22))
    assert dub.kind == "reply"
    assert "mikai_direct" in dub.steps
    assert "української озвучки" in dub.messages[0].text
    assert "Інший тестовий тайтл" in dub.messages[0].text
    assert "2 серії" in dub.messages[0].text
    assert 'href="https://mikai.me/anime/12-other-title"' in dub.messages[0].text
    assert "Вигаданий серіал" not in dub.messages[0].text
    assert reply.calls == 0

    team = await turns.handle(turn(text="Melodic Voice", telegram_message_id=23))
    assert team.kind == "reply"
    assert "mikai_direct" in team.steps
    assert "Останні релізи Melodic Voice" in team.messages[0].text
    assert "4 серії" in team.messages[0].text
    assert 'href="https://mikai.me/anime/11-test-title"' in team.messages[0].text
    assert "Вигаданий серіал" not in team.messages[0].text
    assert reply.calls == 0


class _BrokenMelvoice(_TeamAnime):
    async def latest_team_releases(self, limit: int = 8) -> list[dict]:
        raise RuntimeError("melvoice ranking unavailable")


class _ChannelLinks:
    async def attach(self, rows: list[dict]) -> list[dict]:
        linked = []
        for row in rows:
            item = dict(row)
            item["telegram_url"] = "https://t.me/melvoice/4193"
            item["video_url"] = "https://t.me/melvoice/4193"
            linked.append(item)
        return linked


@pytest.mark.asyncio
async def test_anime_news_still_answers_when_melvoice_lookup_fails(sessions) -> None:
    turns, reply, _intent, _vibe = await build_turns(sessions, anime=_BrokenMelvoice())
    result = await turns.handle(turn(text="Юко що там нового в аніме", telegram_message_id=41))
    assert "mikai_direct" in result.steps
    assert "Тестовий тайтл" in result.messages[0].text
    assert "https://mikai.me/anime/11-test-title" in result.messages[0].text
    assert "Останні релізи Melodic Voice" not in result.messages[0].text
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_anime_news_adds_a_confident_channel_link(sessions) -> None:
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        anime=_TeamAnime(),
        melvoice_channel=_ChannelLinks(),
    )
    result = await turns.handle(turn(text="Юко, новини аніме", telegram_message_id=42))
    text = result.messages[0].text
    assert "Останні релізи Melodic Voice" in text
    assert 'href="https://t.me/melvoice/4193"' in text
    assert "Дивитися в Telegram" in text
    assert 'href="https://mikai.me/anime/11-test-title"' in text
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_latin_team_name_keeps_ukrainian_when_telegram_language_is_english(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    anime = _TeamAnime()
    turns, reply, _intent, _vibe = await build_turns(sessions, anime=anime)

    asked = await turns.handle(
        turn(text="Юко, що озвучив Melodic Voice", language_code="en", telegram_message_id=31)
    )
    assert asked.language == "uk"
    assert "Тестовий тайтл" in asked.messages[0].text
    assert "Latest" not in asked.messages[0].text

    team = await turns.handle(
        turn(text="Melodic Voice", language_code="en", telegram_message_id=32)
    )
    assert team.kind == "reply"
    assert team.language == "uk"
    assert "Останні релізи Melodic Voice" in team.messages[0].text
    assert "Latest Melodic Voice releases" not in team.messages[0].text
    assert reply.calls == 0

    english = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="What did Melodic Voice dub?",
            language_code="uk",
            telegram_message_id=33,
        )
    )
    assert english.language == "en"
    assert "Data: mikai.me" in english.messages[0].text
    assert "Дані: mikai.me" not in english.messages[0].text


class _LatinTitleAnime(_TeamAnime):
    async def team_works_snapshot(self, title_query: str | None = None) -> dict:
        snapshot = await super().team_works_snapshot(title_query)
        for section in ("recent", "unfinished"):
            for item in snapshot[section]:
                item["title"] = "Violet Evergarden"
                item["title_ukrainian"] = ""
                item["title_english"] = "Violet Evergarden"
                item["progress"] = "Melvoice (dub): 4 episodes, last episode 4 of 12"
        return snapshot


@pytest.mark.asyncio
async def test_bare_team_name_follows_the_ukrainian_ask_not_a_latin_heavy_reply(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    turns, reply, _intent, _vibe = await build_turns(sessions, anime=_LatinTitleAnime())
    asked = await turns.handle(
        turn(text="Юко, що озвучив Melodic Voice", language_code="en", telegram_message_id=41)
    )
    assert asked.language == "uk"
    assert "Violet Evergarden" in asked.messages[0].text

    team = await turns.handle(
        turn(text="Melodic Voice", language_code="en", telegram_message_id=42)
    )
    assert team.language == "uk"
    assert "Останні релізи Melodic Voice" in team.messages[0].text
    assert reply.calls == 0
