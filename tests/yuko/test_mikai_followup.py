from __future__ import annotations

import pytest

from tests.yuko.fakes import FakeAnime
from tests.yuko.helpers import build_turns, turn
from yuko.domain.turn import ReplyDraft
from yuko.services.commands import CommandService
from yuko.services.privacy import PrivacyService
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.ops import PostgresOpsRepository
from yuko.repositories.users import PostgresUserRepository


class _TeamAnime(FakeAnime):
    def mentions_primary_team(self, text: str) -> bool:
        haystack = (text or "").casefold()
        return "melvoice" in haystack or "melodic voice" in haystack

    def catalog_query(self, query: str) -> str:
        return query

    async def team_works_snapshot(self, title_query: str | None = None) -> dict:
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
                }
            ],
            "unfinished": [
                {
                    "title": "Тестовий тайтл",
                    "title_ukrainian": "Тестовий тайтл",
                    "progress": "Melvoice (dub): 4 episodes of 12",
                    "url": "https://mikai.me/anime/11-test-title",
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
                "url": "https://mikai.me/anime/11-test-title",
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
    assert "Останні релізи Melvoice" in releases.messages[0].text
    assert "серія 4" in releases.messages[0].text
    assert "https://mikai.me/anime/11-test-title" in releases.messages[0].text
    assert reply.calls == 0

    link = await turns.handle(turn(text="Юко, дай посилання", telegram_message_id=11))
    assert "mikai_direct" in link.steps
    assert "https://mikai.me/anime/11-test-title" in link.messages[0].text
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_team_works_reply_keeps_progress_and_links(sessions) -> None:
    turns, reply, _intent, _vibe = await build_turns(sessions, anime=_TeamAnime())
    result = await turns.handle(turn(text="Юко, що озвучив Melodic Voice"))
    text = result.messages[0].text
    assert "Тестовий тайтл" in text
    assert "4 episodes of 12" in text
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
    assert result.poster_credit == "Poster: Poster Author, Melvoice"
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
