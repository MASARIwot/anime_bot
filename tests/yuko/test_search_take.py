"""Join-adjacent /search take: one grounded Yuko sentence, snippets only."""

from __future__ import annotations

import pytest

from tests.yuko.fakes import FakeAnime, FakeWeb
from yuko.agents.search_take import search_take_prompt
from yuko.domain.search_take import SearchTakePolicy
from yuko.i18n import en, uk
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.ops import PostgresOpsRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.commands import CommandService
from yuko.services.privacy import PrivacyService
from yuko.services.rich_docs import search_document
from yuko.telegram.presenters.rich import blocks_for


SNIPPETS = (
    "Frieren is a 2023 anime about an elf mage after the demon king falls.",
    "The series follows Frieren and her young companions.",
)
GROUNDED = "Frieren is a 2023 anime about an elf mage."
INVENTED = "Frieren won the 2024 Oscar for Netflix."


class FakeTake:
    def __init__(self, text: str = "", error: Exception | None = None) -> None:
        self.text = text
        self.error = error
        self.calls = 0
        self.last_snippets: tuple[str, ...] = ()
        self.last_language = ""

    async def write(self, *, snippets, language: str) -> str:
        self.calls += 1
        self.last_snippets = tuple(snippets)
        self.last_language = language
        if self.error:
            raise self.error
        return self.text


class SnippetWeb(FakeWeb):
    async def results(self, query: str, limit: int = 5) -> list[dict[str, str]]:
        return [
            {
                "title": "Frieren",
                "snippet": SNIPPETS[0],
                "url": "https://example.test/frieren",
            },
            {
                "title": "Companions",
                "snippet": SNIPPETS[1],
                "url": "https://example.test/cast",
            },
        ]


def _commands(sessions, *, web=None, search_take=None) -> CommandService:
    users = PostgresUserRepository(sessions)
    return CommandService(
        users=users,
        privacy=PrivacyService(users),
        menu=PostgresMenuRepository(sessions),
        ops=PostgresOpsRepository(sessions),
        moderation=PostgresModerationRepository(sessions),
        anime=FakeAnime(),
        web=web if web is not None else SnippetWeb(),
        search_take=search_take,
    )


def test_grounded_take_accepts_snippet_facts_only() -> None:
    policy = SearchTakePolicy()
    assert policy.accept(GROUNDED, snippets=SNIPPETS) == GROUNDED
    uk_line = "Фрірен — ельф-маг після падіння короля демонів."
    uk_snippets = ("Фрірен — аніме про ельфа-мага після падіння короля демонів.",)
    assert policy.accept(uk_line, snippets=uk_snippets) == uk_line


def test_grounded_take_rejects_invented_facts() -> None:
    policy = SearchTakePolicy()
    assert policy.accept(INVENTED, snippets=SNIPPETS) is None
    assert policy.accept("Frieren is a 2023 anime. She won an Oscar.", snippets=SNIPPETS) is None
    assert policy.accept("Ось що знайшла~", snippets=SNIPPETS) is None
    assert policy.accept(GROUNDED, snippets=()) is None
    assert policy.accept("<b>Frieren</b> is a 2023 anime.", snippets=SNIPPETS) is None


def test_search_take_prompt_lists_snippets_not_outside_facts() -> None:
    prompt = search_take_prompt(snippets=SNIPPETS, language="uk")
    assert "Language: Ukrainian" in prompt
    assert SNIPPETS[0] in prompt
    assert "Oscar" not in prompt
    english = search_take_prompt(snippets=SNIPPETS, language="en")
    assert "Language: English" in english


@pytest.mark.asyncio
async def test_search_puts_grounded_take_above_results(sessions) -> None:
    writer = FakeTake(GROUNDED)
    commands = _commands(sessions, search_take=writer)
    text = await commands.search("frieren", "en")
    assert text.startswith(GROUNDED)
    assert text.index(GROUNDED) < text.index("Results for:")
    assert "https://example.test/frieren" in text
    assert writer.calls == 1
    assert writer.last_snippets == SNIPPETS
    assert writer.last_language == "en"
    assert "Oscar" not in text


@pytest.mark.asyncio
async def test_search_drops_ungrounded_take_and_keeps_results(sessions) -> None:
    commands = _commands(sessions, search_take=FakeTake(INVENTED))
    text = await commands.search("frieren", "uk")
    assert INVENTED not in text
    assert "Oscar" not in text
    assert text.startswith(uk.SEARCH_TITLE.format(query="frieren"))
    assert "Frieren is a 2023 anime" in text


@pytest.mark.asyncio
async def test_search_keeps_results_when_take_model_fails(sessions) -> None:
    commands = _commands(sessions, search_take=FakeTake(error=TimeoutError("late")))
    text = await commands.search("frieren", "en")
    assert text.startswith(en.SEARCH_TITLE.format(query="frieren"))
    assert GROUNDED not in text
    assert "https://example.test/frieren" in text


@pytest.mark.asyncio
async def test_search_without_take_writer_keeps_plain_results(sessions) -> None:
    commands = _commands(sessions)
    text = await commands.search("frieren", "en")
    assert text.startswith(en.SEARCH_TITLE.format(query="frieren"))
    assert "1. Frieren" in text or ">1. Frieren</b></a>" in text


@pytest.mark.asyncio
async def test_search_screen_rich_intro_is_the_grounded_take(sessions) -> None:
    commands = _commands(sessions, search_take=FakeTake(GROUNDED))
    screen = await commands.search_screen("frieren", "en")
    assert screen.rich is not None
    assert screen.rich.intro == GROUNDED
    blocks = blocks_for(screen.rich)
    assert getattr(blocks[0], "text", None) == GROUNDED
    document = search_document("Результати", [("Frieren", "https://example.test", SNIPPETS[0])], intro=GROUNDED)
    rich_blocks = blocks_for(document)
    assert getattr(rich_blocks[0], "text", None) == GROUNDED
    assert getattr(rich_blocks[1], "text", None) == "Результати"


@pytest.mark.asyncio
async def test_empty_search_does_not_ask_for_a_take(sessions) -> None:
    writer = FakeTake(GROUNDED)
    commands = _commands(sessions, web=FakeWeb(miss=True), search_take=writer)
    text = await commands.search("nothing-here", "uk")
    assert text == uk.SEARCH_EMPTY
    assert writer.calls == 0
