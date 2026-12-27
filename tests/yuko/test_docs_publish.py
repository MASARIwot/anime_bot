"""Public /docs: Markdown→Telegraph publish."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path

import pytest

from yuko.domain.docs import TelegraphDocsPage
from yuko.integrations.telegraph import TelegraphAccount, TelegraphError, TelegraphPage
from yuko.repositories.telegraph_docs import PostgresTelegraphDocsRepository
from yuko.services.docs_markdown import markdown_title_and_nodes
from yuko.services.docs_mermaid import extract_mermaid_blocks, mermaid_digest
from yuko.services.docs_pages import (
    TELEGRAPH_CONTENT_LIMIT,
    linked_page_nodes,
    next_continuation_path,
    split_telegraph_nodes,
    telegraph_payload_size,
)
from yuko.services.docs_publish import DOC_CATALOG, DocsPublishService, REPO_ROOT
from yuko.services.language import detect_language
from yuko.settings import ConfigLoader


def test_doc_catalog_files_exist_on_disk() -> None:
    """Runtime /docs and /capabilities read these paths; the Docker image must ship the same tree."""
    assert DOC_CATALOG["architecture"] == {"en": Path("docs/architecture.md")}
    assert DOC_CATALOG["capabilities"] == {
        "uk": Path("docs/capabilities.uk.md"),
        "en": Path("docs/capabilities.md"),
    }
    for doc_id, variants in DOC_CATALOG.items():
        for language, relative in variants.items():
            path = (REPO_ROOT / relative).resolve()
            assert path.is_file(), f"{doc_id}/{language}: missing {relative} under {REPO_ROOT}"
            assert path.stat().st_size > 0, f"{doc_id}/{language}: empty {relative}"


def test_capabilities_default_variant_is_ukrainian() -> None:
    assert DocsPublishService.variant("capabilities") == "uk"
    assert DocsPublishService.variant("capabilities", "uk") == "uk"
    assert DocsPublishService.variant("capabilities", "en") == "en"
    assert DocsPublishService.variant("capabilities", "de") == "uk"
    assert DocsPublishService.variant("architecture", "uk") == "en"


_SLASH_COMMAND = re.compile(r"(?<![\w/])/[a-z][a-z_]*")


def _capabilities(language: str) -> str:
    return (REPO_ROOT / DOC_CATALOG["capabilities"][language]).read_text(encoding="utf-8")


def test_capabilities_pages_stay_in_step() -> None:
    """Both languages list the same commands and sections, so neither page drifts."""
    uk_page, en_page = _capabilities("uk"), _capabilities("en")
    assert set(_SLASH_COMMAND.findall(uk_page)) == set(_SLASH_COMMAND.findall(en_page))
    uk_sections = [line for line in uk_page.splitlines() if line.startswith("## ")]
    en_sections = [line for line in en_page.splitlines() if line.startswith("## ")]
    assert len(uk_sections) == len(en_sections)
    uk_rows = [line for line in uk_page.splitlines() if line.startswith("| `/")]
    en_rows = [line for line in en_page.splitlines() if line.startswith("| `/")]
    assert len(uk_rows) == len(en_rows)


def test_ukrainian_capabilities_page_reads_ukrainian() -> None:
    markdown = _capabilities("uk")
    title, nodes = markdown_title_and_nodes(markdown)
    pages = _linked_pages(nodes, language="uk")
    assert title.startswith("Що вміє Юко")
    assert pages
    assert len(json.dumps(nodes, ensure_ascii=True).encode("utf-8")) >= TELEGRAPH_CONTENT_LIMIT
    _assert_pages_under_cap(pages)
    assert detect_language(markdown) == "uk"
    for english_heading in ("## Who she is", "## Commands", "## Lookups", "| What it does |"):
        assert english_heading not in markdown
    assert "/capabilities en" in markdown


class _NoDiagrams:
    async def telegraph_urls(self, markdown: str) -> dict[str, str]:
        return {}


class _FailingTokenStore:
    async def get_access_token(self) -> str | None:
        return None

    async def save_access_token(self, access_token: str) -> None:
        raise RuntimeError(
            "INSERT INTO telegraph_account failed "
            f"[parameters: {{'access_token': '{access_token}'}}]"
        )

    async def list_pages(self) -> list[TelegraphDocsPage]:
        return []

    async def save_page(self, page: TelegraphDocsPage) -> None:
        return None

    async def delete_page(self, *, doc_id: str, language: str, page_index: int) -> None:
        return None


class _FakeDiagrams:
    def __init__(self, urls: dict[str, str]) -> None:
        self.urls = urls
        self.seen: list[str] = []

    async def telegraph_urls(self, markdown: str) -> dict[str, str]:
        self.seen.append(markdown)
        return dict(self.urls)


class FakeTelegraph:
    def __init__(self) -> None:
        self.accounts = 0
        self.created: list[dict] = []
        self.edited: list[dict] = []
        self.pages: dict[str, dict] = {}
        self.fail_edit = False
        self.fail_edit_paths: set[str] = set()
        self.fail_get_paths: set[str] = set()
        self.fail_create = False
        self.fail_create_after: int | None = None
        self.token = "tok-test"
        self.strict_token = False

    def _check_token(self, access_token: str) -> None:
        if self.strict_token and access_token != self.token:
            raise TelegraphError("ACCESS_TOKEN_INVALID")

    def _store_page(self, path: str, title: str, content) -> None:
        self.pages[path] = {"title": title, "content": content}

    async def create_account(self, *, short_name: str, author_name: str = "", author_url: str = ""):
        self.accounts += 1
        return TelegraphAccount(
            short_name=short_name,
            author_name=author_name,
            access_token=self.token,
            author_url=author_url,
        )

    async def create_page(
        self,
        *,
        access_token: str,
        title: str,
        content,
        author_name: str = "",
        author_url: str = "",
    ):
        self._check_token(access_token)
        if self.fail_create or (
            self.fail_create_after is not None and len(self.created) >= self.fail_create_after
        ):
            raise TelegraphError("CREATE_FAILED")
        path = f"Doc-{len(self.created) + 1}"
        page = TelegraphPage(
            path=path,
            url=f"https://telegra.ph/{path}",
            title=title,
        )
        self.created.append(
            {
                "access_token": access_token,
                "title": title,
                "content": content,
                "author_name": author_name,
                "path": path,
            }
        )
        self._store_page(path, title, content)
        return page

    async def edit_page(
        self,
        *,
        access_token: str,
        path: str,
        title: str,
        content,
        author_name: str = "",
        author_url: str = "",
    ):
        self._check_token(access_token)
        if self.fail_edit or path in self.fail_edit_paths:
            raise TelegraphError("PAGE_NOT_FOUND")
        self.edited.append(
            {
                "access_token": access_token,
                "path": path,
                "title": title,
                "content": content,
                "author_name": author_name,
            }
        )
        self._store_page(path, title, content)
        return TelegraphPage(path=path, url=f"https://telegra.ph/{path}", title=title)

    async def get_page(self, *, path: str, return_content: bool = True):
        if path in self.fail_get_paths:
            raise TelegraphError("PAGE_NOT_FOUND")
        stored = self.pages.get(path)
        if stored is None:
            raise TelegraphError("PAGE_NOT_FOUND")
        return TelegraphPage(
            path=path,
            url=f"https://telegra.ph/{path}",
            title=stored["title"],
            content=stored["content"] if return_content else None,
        )


def test_markdown_title_and_basic_nodes() -> None:
    markdown = "# Hello Title\n\nIntro **bold** and `code`.\n\n## Section\n\n- one\n- two\n"
    title, nodes = markdown_title_and_nodes(markdown)
    assert title == "Hello Title"
    assert nodes[0]["tag"] == "p"
    assert any(isinstance(child, dict) and child.get("tag") == "strong" for child in nodes[0]["children"])
    assert any(node.get("tag") == "h3" for node in nodes if isinstance(node, dict))
    assert any(node.get("tag") == "ul" for node in nodes if isinstance(node, dict))


def test_markdown_tables_become_pre() -> None:
    markdown = "# T\n\n| A | B |\n|---|---|\n| 1 | 2 |\n"
    _title, nodes = markdown_title_and_nodes(markdown)
    assert nodes[0]["tag"] == "pre"
    assert "A | B" in nodes[0]["children"][0]


def test_architecture_markdown_keeps_mermaid_source() -> None:
    text = (REPO_ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    blocks = extract_mermaid_blocks(text)
    assert len(blocks) == 3
    assert all(block.source.startswith("flowchart") for block in blocks)
    assert "```mermaid" in text


def test_mermaid_without_image_url_stays_pre() -> None:
    markdown = "# T\n\n```mermaid\nflowchart TB\n  A-->B\n```\n"
    _title, nodes = markdown_title_and_nodes(markdown)
    assert nodes[0]["tag"] == "pre"
    assert "flowchart TB" in nodes[0]["children"][0]


def test_mermaid_with_image_url_becomes_figure() -> None:
    source = "flowchart TB\n  A-->B"
    markdown = f"# T\n\n```mermaid\n{source}\n```\n"
    url = "https://mermaid.ink/img/example?type=png"
    _title, nodes = markdown_title_and_nodes(
        markdown,
        diagram_urls={mermaid_digest(source): url},
    )
    assert nodes[0]["tag"] == "figure"
    image = nodes[0]["children"][0]
    assert image["tag"] == "img"
    assert image["attrs"]["src"] == url


def _linked_pages(nodes: list, *, language: str) -> list[list]:
    chunks = split_telegraph_nodes(nodes, language=language)
    if len(chunks) == 1:
        return chunks
    urls = [f"https://telegra.ph/Doc-{index + 1}" for index in range(len(chunks))]
    return linked_page_nodes(chunks, urls, language=language)


def _assert_pages_under_cap(pages: list[list]) -> None:
    assert pages
    for page in pages:
        assert telegraph_payload_size(page) < TELEGRAPH_CONTENT_LIMIT


def test_capabilities_telegraph_payload_stays_under_64kb() -> None:
    markdown = (REPO_ROOT / "docs" / "capabilities.md").read_text(encoding="utf-8")
    title, nodes = markdown_title_and_nodes(markdown)
    pages = _linked_pages(nodes, language="en")
    assert title.startswith("Yuko capabilities")
    _assert_pages_under_cap(pages)
    assert "/capabilities" in markdown
    assert "/taro" in markdown
    assert "tarot spread" in markdown
    assert "розклади карти таро" in markdown.lower()


def test_architecture_telegraph_pages_stay_under_64kb() -> None:
    markdown = (REPO_ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    blocks = extract_mermaid_blocks(markdown)
    urls = {
        block.digest: f"https://mermaid.ink/img/{block.digest}?type=png"
        for block in blocks
    }
    _title, nodes = markdown_title_and_nodes(markdown, diagram_urls=urls)
    pages = _linked_pages(nodes, language="en")
    _assert_pages_under_cap(pages)
    figures = [
        node
        for page in pages
        for node in page
        if isinstance(node, dict) and node.get("tag") == "figure"
    ]
    assert len(figures) == 3
    assert not any(
        isinstance(node, dict)
        and node.get("tag") == "pre"
        and "flowchart" in str(node.get("children"))
        for page in pages
        for node in page
    )


def test_architecture_source_can_grow_past_one_telegraph_page() -> None:
    markdown = (REPO_ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    grown = markdown + "\n\n## Extra living note\n\n" + ("Accurate architecture sentence. " * 400)
    _title, nodes = markdown_title_and_nodes(grown)
    assert telegraph_payload_size(nodes) >= TELEGRAPH_CONTENT_LIMIT
    pages = _linked_pages(nodes, language="en")
    assert len(pages) >= 2
    _assert_pages_under_cap(pages)
    assert "Accurate architecture sentence." in str(pages[-1])
    assert "Next page" in str(pages[0])
    assert "Previous page" in str(pages[1])


@pytest.mark.asyncio
async def test_publish_current_ukrainian_capabilities_keeps_each_page_under_cap(
    settings: ConfigLoader, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    source = (REPO_ROOT / "docs" / "capabilities.uk.md").read_text(encoding="utf-8")
    (tmp_path / "docs" / "capabilities.uk.md").write_text(source, encoding="utf-8")
    client = FakeTelegraph()
    docs = DocsPublishService(settings, client, repo_root=tmp_path, diagrams=_NoDiagrams())

    result = await docs.publish("capabilities")

    assert result.language == "uk"
    assert result.url.startswith("https://telegra.ph/")
    assert client.created
    published = "".join(str(page["content"]) for page in client.created)
    for page in client.created:
        assert telegraph_payload_size(page["content"]) < TELEGRAPH_CONTENT_LIMIT
    assert "Що вміє Юко" in published or "Юко" in published


def test_ukrainian_capabilities_source_can_grow_past_one_telegraph_page() -> None:
    markdown = (REPO_ROOT / "docs" / "capabilities.uk.md").read_text(encoding="utf-8")
    grown = markdown + "\n\n## Додаткова нотатка\n\n" + ("Точне речення про можливості. " * 400)
    _title, nodes = markdown_title_and_nodes(grown)
    pages = _linked_pages(nodes, language="uk")
    assert telegraph_payload_size(nodes) >= TELEGRAPH_CONTENT_LIMIT
    assert len(pages) >= 2
    _assert_pages_under_cap(pages)
    assert "Наступна сторінка" in str(pages[0])
    assert "Попередня сторінка" in str(pages[1])


@pytest.mark.asyncio
async def test_publish_ukrainian_capabilities_over_cap_uses_linked_pages(
    settings: ConfigLoader, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    source = (REPO_ROOT / "docs" / "capabilities.uk.md").read_text(encoding="utf-8")
    grown = source + "\n\n## Додаткова нотатка\n\n" + ("Точне речення про можливості. " * 400)
    (tmp_path / "docs" / "capabilities.uk.md").write_text(grown, encoding="utf-8")
    _title, nodes = markdown_title_and_nodes(grown)
    assert telegraph_payload_size(nodes) >= TELEGRAPH_CONTENT_LIMIT
    client = FakeTelegraph()
    docs = DocsPublishService(settings, client, repo_root=tmp_path, diagrams=_NoDiagrams())

    result = await docs.publish("capabilities")

    assert result.language == "uk"
    assert result.url.startswith("https://telegra.ph/")
    assert len(client.created) >= 2
    first_linked = next(
        item for item in reversed(client.edited) if item["path"] == result.path
    )
    published = "".join(str(page["content"]) for page in client.created)
    for page in client.created:
        assert telegraph_payload_size(page["content"]) < TELEGRAPH_CONTENT_LIMIT
    assert telegraph_payload_size(first_linked["content"]) < TELEGRAPH_CONTENT_LIMIT
    assert "Точне речення про можливості." in published
    assert "Наступна сторінка" in str(first_linked["content"])


@pytest.mark.asyncio
async def test_publish_reads_disk_and_creates(settings: ConfigLoader, tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        "# Yuko architecture\n\nFresh from disk.\n",
        encoding="utf-8",
    )
    client = FakeTelegraph()
    docs = DocsPublishService(settings, client, repo_root=tmp_path, diagrams=_NoDiagrams())

    first = await docs.publish("architecture")
    assert first.mode == "create"
    assert first.url.startswith("https://telegra.ph/")
    assert client.accounts == 1
    assert len(client.created) == 1
    assert client.created[0]["title"] == "Yuko architecture"
    assert "Fresh from disk" in str(client.created[0]["content"])

    # Second call in-process edits the remembered path (still re-reads disk).
    (tmp_path / "docs" / "architecture.md").write_text(
        "# Yuko architecture\n\nUpdated after deploy.\n",
        encoding="utf-8",
    )
    second = await docs.publish("architecture")
    assert second.mode == "edit"
    assert second.path == first.path
    assert second.url == first.url
    assert len(client.edited) == 1
    assert "Updated after deploy" in str(client.edited[0]["content"])
    assert client.accounts == 1  # token reused


@pytest.mark.asyncio
async def test_publish_edits_configured_path(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, tmp_path: Path
) -> None:
    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", "configured-token")
    monkeypatch.setenv("TELEGRAPH_DOCS_PATH", "Stable-Arch-Path")
    configured = ConfigLoader.from_environment(_env_file=None)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text("# Title\n\nHi.\n", encoding="utf-8")
    client = FakeTelegraph()
    docs = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams()
    )

    result = await docs.publish()
    assert result.mode == "edit"
    assert result.path == "Stable-Arch-Path"
    assert client.accounts == 0
    assert client.edited[0]["access_token"] == "configured-token"
    assert client.edited[0]["path"] == "Stable-Arch-Path"


@pytest.mark.asyncio
async def test_publish_falls_back_to_create_when_edit_fails(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, tmp_path: Path
) -> None:
    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", "configured-token")
    monkeypatch.setenv("TELEGRAPH_DOCS_PATH", "Gone-Path")
    configured = ConfigLoader.from_environment(_env_file=None)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text("# Title\n\nHi.\n", encoding="utf-8")
    client = FakeTelegraph()
    client.fail_edit = True
    docs = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams()
    )

    result = await docs.publish()
    assert result.mode == "create"
    assert len(client.edited) == 0
    assert len(client.created) == 1


@pytest.mark.asyncio
async def test_publish_embeds_mermaid_diagram_images(
    settings: ConfigLoader, tmp_path: Path
) -> None:
    source = "flowchart TB\n  Start-->End"
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        f"# Arch\n\n```mermaid\n{source}\n```\n",
        encoding="utf-8",
    )
    url = "https://mermaid.ink/img/embedded?type=png"
    diagrams = _FakeDiagrams({mermaid_digest(source): url})
    client = FakeTelegraph()
    docs = DocsPublishService(
        settings, client, repo_root=tmp_path, diagrams=diagrams
    )

    result = await docs.publish()
    assert result.mode == "create"
    content = client.created[0]["content"]
    figures = [node for node in content if isinstance(node, dict) and node.get("tag") == "figure"]
    assert len(figures) == 1
    assert figures[0]["children"][0]["attrs"]["src"] == url
    assert "flowchart TB" not in str(content)
    assert diagrams.seen


@pytest.mark.asyncio
async def test_publish_capabilities_uses_its_own_page(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, tmp_path: Path
) -> None:
    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", "configured-token")
    monkeypatch.setenv("TELEGRAPH_DOCS_PATH", "Stable-Arch-Path")
    monkeypatch.setenv("TELEGRAPH_CAPABILITIES_PATH", "Stable-Caps-Path")
    configured = ConfigLoader.from_environment(_env_file=None)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text("# Arch\n\nArchitecture body.\n", encoding="utf-8")
    (tmp_path / "docs" / "capabilities.uk.md").write_text(
        "# Що вміє Юко\n\nВідкрийте через /capabilities.\n",
        encoding="utf-8",
    )
    client = FakeTelegraph()
    docs = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams()
    )

    architecture = await docs.publish("architecture")
    capabilities = await docs.publish("capabilities")

    assert architecture.mode == "edit"
    assert architecture.path == "Stable-Arch-Path"
    assert capabilities.mode == "edit"
    assert capabilities.path == "Stable-Caps-Path"
    assert capabilities.doc_id == "capabilities"
    assert [item["path"] for item in client.edited] == ["Stable-Arch-Path", "Stable-Caps-Path"]
    assert "Architecture body" in str(client.edited[0]["content"])
    assert capabilities.language == "uk"
    assert "Відкрийте через /capabilities" in str(client.edited[1]["content"])
    assert client.accounts == 0


@pytest.mark.asyncio
async def test_publish_capabilities_does_not_reuse_architecture_path(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, tmp_path: Path
) -> None:
    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", "configured-token")
    monkeypatch.setenv("TELEGRAPH_DOCS_PATH", "Stable-Arch-Path")
    configured = ConfigLoader.from_environment(_env_file=None)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text("# Arch\n\nArchitecture body.\n", encoding="utf-8")
    (tmp_path / "docs" / "capabilities.uk.md").write_text(
        "# Що вміє Юко\n\nЖивий список.\n",
        encoding="utf-8",
    )
    client = FakeTelegraph()
    docs = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams()
    )

    result = await docs.publish("capabilities")
    assert result.mode == "create"
    assert result.path != "Stable-Arch-Path"
    assert client.edited == []
    assert "Живий список" in str(client.created[0]["content"])


@pytest.mark.asyncio
async def test_publish_capabilities_keeps_a_page_per_language(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, tmp_path: Path
) -> None:
    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", "configured-token")
    monkeypatch.setenv("TELEGRAPH_CAPABILITIES_PATH", "Stable-Caps-Uk")
    monkeypatch.setenv("TELEGRAPH_CAPABILITIES_EN_PATH", "Stable-Caps-En")
    configured = ConfigLoader.from_environment(_env_file=None)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "capabilities.uk.md").write_text(
        "# Що вміє Юко\n\nУкраїнська сторінка.\n", encoding="utf-8"
    )
    (tmp_path / "docs" / "capabilities.md").write_text(
        "# Yuko capabilities\n\nEnglish page.\n", encoding="utf-8"
    )
    client = FakeTelegraph()
    docs = DocsPublishService(configured, client, repo_root=tmp_path, diagrams=_NoDiagrams())

    default = await docs.publish("capabilities")
    ukrainian = await docs.publish("capabilities", "uk")
    english = await docs.publish("capabilities", "en")

    assert (default.path, default.language) == ("Stable-Caps-Uk", "uk")
    assert (ukrainian.path, ukrainian.language) == ("Stable-Caps-Uk", "uk")
    assert (english.path, english.language) == ("Stable-Caps-En", "en")
    assert [item["title"] for item in client.edited] == [
        "Що вміє Юко",
        "Що вміє Юко",
        "Yuko capabilities",
    ]
    assert "Українська сторінка" in str(client.edited[0]["content"])
    assert "English page" in str(client.edited[2]["content"])


@pytest.mark.asyncio
async def test_publish_english_capabilities_without_path_creates_its_own_page(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, tmp_path: Path
) -> None:
    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", "configured-token")
    monkeypatch.setenv("TELEGRAPH_CAPABILITIES_PATH", "Stable-Caps-Uk")
    configured = ConfigLoader.from_environment(_env_file=None)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "capabilities.uk.md").write_text("# Що вміє Юко\n\nUA.\n", encoding="utf-8")
    (tmp_path / "docs" / "capabilities.md").write_text("# Yuko capabilities\n\nEN.\n", encoding="utf-8")
    client = FakeTelegraph()
    docs = DocsPublishService(configured, client, repo_root=tmp_path, diagrams=_NoDiagrams())

    english = await docs.publish("capabilities", "en")
    again = await docs.publish("capabilities", "en")

    assert english.mode == "create"
    assert english.path != "Stable-Caps-Uk"
    assert again.mode == "edit"
    assert again.path == english.path
    assert [item["path"] for item in client.edited] == [english.path]


def _oversized_markdown(title: str, heading: str, sentence: str) -> str:
    sections = [
        f"## {heading} {index}\n\n{sentence * 80}"
        for index in range(24)
    ]
    return f"# {title}\n\n" + "\n\n".join(sections)


@pytest.mark.asyncio
async def test_publish_splits_oversized_architecture_across_linked_pages(
    settings: ConfigLoader, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        _oversized_markdown(
            "Yuko architecture",
            "Section",
            "The living map keeps this accurate sentence. ",
        ),
        encoding="utf-8",
    )
    client = FakeTelegraph()
    docs = DocsPublishService(settings, client, repo_root=tmp_path, diagrams=_NoDiagrams())

    result = await docs.publish("architecture")

    assert result.url.startswith("https://telegra.ph/")
    assert result.path in {item["path"] for item in client.created}
    assert len(client.created) >= 2
    first_linked = next(
        item for item in reversed(client.edited) if item["path"] == result.path
    )
    assert telegraph_payload_size(first_linked["content"]) < TELEGRAPH_CONTENT_LIMIT
    assert "Next page" in str(first_linked["content"])
    continuation = next(item for item in client.created if item["path"] != result.path)
    second_linked = next(
        item for item in reversed(client.edited) if item["path"] == continuation["path"]
    )
    assert telegraph_payload_size(second_linked["content"]) < TELEGRAPH_CONTENT_LIMIT
    assert "Previous page" in str(second_linked["content"])
    published = "".join(str(item["content"]) for item in client.created)
    assert "living map keeps this accurate sentence" in published

    again = await docs.publish("architecture")
    assert again.mode == "edit"
    assert again.path == result.path
    assert again.url == result.url


@pytest.mark.asyncio
async def test_publish_splits_oversized_ukrainian_capabilities(
    settings: ConfigLoader, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "capabilities.uk.md").write_text(
        _oversized_markdown(
            "Що вміє Юко",
            "Розділ",
            "Точне речення про можливості Юко. ",
        ),
        encoding="utf-8",
    )
    client = FakeTelegraph()
    docs = DocsPublishService(settings, client, repo_root=tmp_path, diagrams=_NoDiagrams())

    result = await docs.publish("capabilities")

    assert result.language == "uk"
    assert result.url.startswith("https://telegra.ph/")
    assert len(client.created) >= 2
    first_linked = next(
        item for item in reversed(client.edited) if item["path"] == result.path
    )
    assert "Наступна сторінка" in str(first_linked["content"])
    assert telegraph_payload_size(first_linked["content"]) < TELEGRAPH_CONTENT_LIMIT


@pytest.mark.asyncio
async def test_failed_split_republish_keeps_the_stable_first_page(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, tmp_path: Path
) -> None:
    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", "configured-token")
    monkeypatch.setenv("TELEGRAPH_DOCS_PATH", "Stable-Arch-Path")
    configured = ConfigLoader.from_environment(_env_file=None)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        _oversized_markdown(
            "Yuko architecture",
            "Section",
            "The living map keeps this accurate sentence. ",
        ),
        encoding="utf-8",
    )
    client = FakeTelegraph()
    docs = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams()
    )

    first = await docs.publish("architecture")
    assert first.path == "Stable-Arch-Path"
    continuation = next(item["path"] for item in client.created)
    stable_before = next(
        item for item in reversed(client.edited) if item["path"] == "Stable-Arch-Path"
    )
    assert "Next page" in str(stable_before["content"])

    client.fail_edit_paths.add(continuation)
    client.fail_create = True
    with pytest.raises(TelegraphError):
        await docs.publish("architecture")

    stable_after = next(
        item for item in reversed(client.edited) if item["path"] == "Stable-Arch-Path"
    )
    assert stable_after["content"] == stable_before["content"]
    assert "Next page" in str(stable_after["content"])


@pytest.mark.asyncio
async def test_replaced_continuation_page_relinks_navigation(
    settings: ConfigLoader, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        _oversized_markdown(
            "Yuko architecture",
            "Section",
            "The living map keeps this accurate sentence. ",
        ),
        encoding="utf-8",
    )
    client = FakeTelegraph()
    docs = DocsPublishService(settings, client, repo_root=tmp_path, diagrams=_NoDiagrams())

    first = await docs.publish("architecture")
    continuation = next(item["path"] for item in client.created if item["path"] != first.path)
    client.fail_edit_paths.add(continuation)

    again = await docs.publish("architecture")
    replacement = next(
        item["path"]
        for item in client.created
        if item["path"] not in {first.path, continuation}
    )
    first_linked = next(
        item for item in reversed(client.edited) if item["path"] == again.path
    )
    assert f"https://telegra.ph/{replacement}" in str(first_linked["content"])
    assert f"https://telegra.ph/{continuation}" not in str(first_linked["content"])


@pytest.mark.asyncio
async def test_overlapping_publishes_share_one_continuation_page(
    settings: ConfigLoader, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        _oversized_markdown(
            "Yuko architecture",
            "Section",
            "The living map keeps this accurate sentence. ",
        ),
        encoding="utf-8",
    )
    client = FakeTelegraph()
    docs = DocsPublishService(settings, client, repo_root=tmp_path, diagrams=_NoDiagrams())

    first, second = await asyncio.gather(
        docs.publish("architecture"),
        docs.publish("architecture"),
    )

    assert first.path == second.path
    continuation_paths = {
        item["path"] for item in client.created if item["path"] != first.path
    }
    assert len(continuation_paths) == 1


def _latest_page(client: FakeTelegraph, path: str) -> dict:
    stored = client.pages.get(path)
    assert stored is not None
    return stored


def test_help_says_continuation_pages_survive_a_restart() -> None:
    from yuko.i18n import en, uk

    assert "after a restart the same pages are used again" in en.HELP_PRIVATE
    assert "після перезапуску знову використовуються ті самі сторінки" in uk.HELP_PRIVATE


def test_next_continuation_path_reads_the_footer_link() -> None:
    nodes = [
        {"tag": "p", "children": ["Body"]},
        {
            "tag": "p",
            "children": [
                {
                    "tag": "a",
                    "attrs": {"href": "https://telegra.ph/Arch-2"},
                    "children": ["Next page"],
                }
            ],
        },
    ]
    assert next_continuation_path(nodes, language="en") == "Arch-2"
    uk_nodes = [
        {
            "tag": "p",
            "children": [
                {
                    "tag": "a",
                    "attrs": {"href": "https://telegra.ph/Caps-2"},
                    "children": ["Наступна сторінка"],
                }
            ],
        }
    ]
    assert next_continuation_path(uk_nodes, language="uk") == "Caps-2"
    assert next_continuation_path(nodes, language="uk") is None


@pytest.mark.asyncio
async def test_restart_reuses_architecture_continuation_page(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, tmp_path: Path
) -> None:
    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", "configured-token")
    monkeypatch.setenv("TELEGRAPH_DOCS_PATH", "Stable-Arch-Path")
    configured = ConfigLoader.from_environment(_env_file=None)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        _oversized_markdown(
            "Yuko architecture",
            "Section",
            "The living map keeps this accurate sentence. ",
        ),
        encoding="utf-8",
    )
    client = FakeTelegraph()
    first_process = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams()
    )

    first = await first_process.publish("architecture")
    continuation = next(item["path"] for item in client.created)
    created_after_first = len(client.created)
    first_linked = _latest_page(client, first.path)
    assert f"https://telegra.ph/{continuation}" in str(first_linked["content"])
    assert "Next page" in str(first_linked["content"])
    assert "Previous page" in str(_latest_page(client, continuation)["content"])

    restarted = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams()
    )
    edited_before_restart = len(client.edited)
    again = await restarted.publish("architecture")

    assert again.mode == "edit"
    assert again.path == first.path
    assert again.url == first.url
    assert len(client.created) == created_after_first
    restart_edits = client.edited[edited_before_restart:]
    assert continuation in {item["path"] for item in restart_edits}
    first_after = _latest_page(client, again.path)
    assert f"https://telegra.ph/{continuation}" in str(first_after["content"])
    assert "Next page" in str(first_after["content"])
    second_after = _latest_page(client, continuation)
    assert "Previous page" in str(second_after["content"])
    assert f"https://telegra.ph/{again.path}" in str(second_after["content"])


@pytest.mark.asyncio
async def test_restart_retires_continuation_when_document_fits_one_page(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, tmp_path: Path
) -> None:
    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", "configured-token")
    monkeypatch.setenv("TELEGRAPH_DOCS_PATH", "Stable-Arch-Path")
    configured = ConfigLoader.from_environment(_env_file=None)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        _oversized_markdown(
            "Yuko architecture",
            "Section",
            "The living map keeps this accurate sentence. ",
        ),
        encoding="utf-8",
    )
    client = FakeTelegraph()
    first_process = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams()
    )
    first = await first_process.publish("architecture")
    continuation = next(item["path"] for item in client.created)

    (tmp_path / "docs" / "architecture.md").write_text(
        "# Yuko architecture\n\nThe living map now fits on one page.\n",
        encoding="utf-8",
    )
    restarted = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams()
    )
    created_before_restart = len(client.created)
    again = await restarted.publish("architecture")

    assert again.path == first.path
    assert len(client.created) == created_before_restart
    first_after = _latest_page(client, again.path)
    assert "The living map now fits on one page." in str(first_after["content"])
    assert "Next page" not in str(first_after["content"])
    retired = _latest_page(client, continuation)
    assert "This page is no longer part of the document." in str(retired["content"])
    assert f"https://telegra.ph/{again.path}" in str(retired["content"])


@pytest.mark.asyncio
async def test_restart_reuses_ukrainian_capabilities_continuation_page(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, tmp_path: Path
) -> None:
    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", "configured-token")
    monkeypatch.setenv("TELEGRAPH_CAPABILITIES_PATH", "Stable-Caps-Uk")
    configured = ConfigLoader.from_environment(_env_file=None)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "capabilities.uk.md").write_text(
        _oversized_markdown(
            "Що вміє Юко",
            "Розділ",
            "Точне речення про можливості Юко. ",
        ),
        encoding="utf-8",
    )
    client = FakeTelegraph()
    first_process = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams()
    )

    first = await first_process.publish("capabilities")
    continuation = next(item["path"] for item in client.created)
    created_after_first = len(client.created)
    assert "Наступна сторінка" in str(_latest_page(client, first.path)["content"])

    restarted = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams()
    )
    again = await restarted.publish("capabilities")

    assert again.language == "uk"
    assert again.path == first.path
    assert len(client.created) == created_after_first
    first_after = _latest_page(client, again.path)
    assert f"https://telegra.ph/{continuation}" in str(first_after["content"])
    assert "Наступна сторінка" in str(first_after["content"])
    assert "Попередня сторінка" in str(_latest_page(client, continuation)["content"])


@pytest.mark.asyncio
async def test_failed_first_page_rewrite_keeps_the_replacement_continuation(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, tmp_path: Path
) -> None:
    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", "configured-token")
    monkeypatch.setenv("TELEGRAPH_DOCS_PATH", "Stable-Arch-Path")
    configured = ConfigLoader.from_environment(_env_file=None)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        _oversized_markdown(
            "Yuko architecture",
            "Section",
            "The living map keeps this accurate sentence. ",
        ),
        encoding="utf-8",
    )
    client = FakeTelegraph()
    docs = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams()
    )

    first = await docs.publish("architecture")
    continuation = next(item["path"] for item in client.created)
    client.fail_edit_paths.update({continuation, "Stable-Arch-Path"})
    original_create = client.create_page
    creates_left = {"n": 1}

    async def create_one_replacement(**kwargs):
        if creates_left["n"] <= 0:
            raise TelegraphError("CREATE_FAILED")
        creates_left["n"] -= 1
        return await original_create(**kwargs)

    client.create_page = create_one_replacement
    with pytest.raises(TelegraphError):
        await docs.publish("architecture")

    replacement = next(
        item["path"] for item in client.created if item["path"] != continuation
    )
    assert f"https://telegra.ph/{continuation}" in str(
        _latest_page(client, first.path)["content"]
    )

    client.fail_edit_paths.clear()
    client.create_page = original_create
    created_before_retry = len(client.created)
    again = await docs.publish("architecture")

    assert again.path == first.path
    assert len(client.created) == created_before_retry
    first_after = _latest_page(client, again.path)
    assert f"https://telegra.ph/{replacement}" in str(first_after["content"])
    assert f"https://telegra.ph/{continuation}" not in str(first_after["content"])
    assert "Previous page" in str(_latest_page(client, replacement)["content"])


def _continuation_chain(client: FakeTelegraph, first_path: str, *, language: str) -> list[str]:
    chain = [first_path]
    seen = {first_path}
    path = first_path
    while True:
        stored = client.pages[path]
        nxt = next_continuation_path(stored["content"], language=language)
        if not nxt or nxt in seen:
            return chain
        chain.append(nxt)
        seen.add(nxt)
        path = nxt


@pytest.mark.asyncio
async def test_restart_reuses_every_continuation_page(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, tmp_path: Path
) -> None:
    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", "configured-token")
    monkeypatch.setenv("TELEGRAPH_DOCS_PATH", "Stable-Arch-Path")
    configured = ConfigLoader.from_environment(_env_file=None)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        _oversized_markdown(
            "Yuko architecture",
            "Section",
            "The living map keeps this accurate sentence. ",
        )
        + "\n\n"
        + _oversized_markdown(
            "Yuko architecture",
            "More",
            "The living map keeps this accurate sentence. ",
        ),
        encoding="utf-8",
    )
    client = FakeTelegraph()
    first_process = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams()
    )
    first = await first_process.publish("architecture")
    chain = _continuation_chain(client, first.path, language="en")
    assert len(chain) >= 3
    created_after_first = len(client.created)

    restarted = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams()
    )
    again = await restarted.publish("architecture")

    assert again.path == first.path
    assert len(client.created) == created_after_first
    assert _continuation_chain(client, again.path, language="en") == chain


@pytest.mark.asyncio
async def test_partial_restart_recovery_does_not_create_a_new_tail(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, tmp_path: Path
) -> None:
    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", "configured-token")
    monkeypatch.setenv("TELEGRAPH_DOCS_PATH", "Stable-Arch-Path")
    configured = ConfigLoader.from_environment(_env_file=None)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        _oversized_markdown(
            "Yuko architecture",
            "Section",
            "The living map keeps this accurate sentence. ",
        )
        + "\n\n"
        + _oversized_markdown(
            "Yuko architecture",
            "More",
            "The living map keeps this accurate sentence. ",
        ),
        encoding="utf-8",
    )
    client = FakeTelegraph()
    first_process = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams()
    )
    first = await first_process.publish("architecture")
    chain = _continuation_chain(client, first.path, language="en")
    assert len(chain) >= 3
    created_after_first = len(client.created)

    restarted = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams()
    )
    client.fail_get_paths.add(chain[-1])
    with pytest.raises(TelegraphError):
        await restarted.publish("architecture")
    assert len(client.created) == created_after_first
    assert _continuation_chain(client, first.path, language="en") == chain

    client.fail_get_paths.clear()
    again = await restarted.publish("architecture")
    assert again.path == first.path
    assert len(client.created) == created_after_first
    assert _continuation_chain(client, again.path, language="en") == chain


@pytest.mark.asyncio
async def test_restart_without_env_reuses_stored_architecture_pages(
    settings: ConfigLoader, sessions, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        _oversized_markdown(
            "Yuko architecture",
            "Section",
            "The living map keeps this accurate sentence. ",
        ),
        encoding="utf-8",
    )
    store = PostgresTelegraphDocsRepository(sessions)
    client = FakeTelegraph()
    first_process = DocsPublishService(
        settings, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )

    first = await first_process.publish("architecture")
    continuation = next(item["path"] for item in client.created if item["path"] != first.path)
    created_after_first = len(client.created)
    assert client.accounts == 1
    stored_pages = await store.list_pages()
    assert {(page.doc_id, page.language, page.page_index, page.path) for page in stored_pages} >= {
        ("architecture", "en", 0, first.path),
        ("architecture", "en", 1, continuation),
    }
    assert await store.get_access_token() == client.token

    restarted = DocsPublishService(
        settings, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )
    edited_before_restart = len(client.edited)
    again = await restarted.publish("architecture")

    assert again.mode == "edit"
    assert again.path == first.path
    assert again.url == first.url
    assert client.accounts == 1
    assert len(client.created) == created_after_first
    restart_edits = client.edited[edited_before_restart:]
    assert continuation in {item["path"] for item in restart_edits}
    first_after = _latest_page(client, again.path)
    assert f"https://telegra.ph/{continuation}" in str(first_after["content"])
    assert "Next page" in str(first_after["content"])
    assert "Previous page" in str(_latest_page(client, continuation)["content"])


@pytest.mark.asyncio
async def test_restart_without_env_reuses_stored_ukrainian_capabilities_pages(
    settings: ConfigLoader, sessions, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "capabilities.uk.md").write_text(
        _oversized_markdown(
            "Що вміє Юко",
            "Розділ",
            "Точне речення про можливості Юко. ",
        ),
        encoding="utf-8",
    )
    store = PostgresTelegraphDocsRepository(sessions)
    client = FakeTelegraph()
    first_process = DocsPublishService(
        settings, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )

    first = await first_process.publish("capabilities")
    continuation = next(item["path"] for item in client.created if item["path"] != first.path)
    created_after_first = len(client.created)

    restarted = DocsPublishService(
        settings, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )
    again = await restarted.publish("capabilities")

    assert again.language == "uk"
    assert again.path == first.path
    assert client.accounts == 1
    assert len(client.created) == created_after_first
    first_after = _latest_page(client, again.path)
    assert f"https://telegra.ph/{continuation}" in str(first_after["content"])
    assert "Наступна сторінка" in str(first_after["content"])
    assert "Попередня сторінка" in str(_latest_page(client, continuation)["content"])


@pytest.mark.asyncio
async def test_restart_without_env_retires_stored_continuation_when_document_fits_one_page(
    settings: ConfigLoader, sessions, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        _oversized_markdown(
            "Yuko architecture",
            "Section",
            "The living map keeps this accurate sentence. ",
        ),
        encoding="utf-8",
    )
    store = PostgresTelegraphDocsRepository(sessions)
    client = FakeTelegraph()
    first_process = DocsPublishService(
        settings, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )
    first = await first_process.publish("architecture")
    continuation = next(item["path"] for item in client.created if item["path"] != first.path)

    (tmp_path / "docs" / "architecture.md").write_text(
        "# Yuko architecture\n\nThe living map now fits on one page.\n",
        encoding="utf-8",
    )
    restarted = DocsPublishService(
        settings, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )
    created_before_restart = len(client.created)
    again = await restarted.publish("architecture")

    assert again.path == first.path
    assert client.accounts == 1
    assert len(client.created) == created_before_restart
    first_after = _latest_page(client, again.path)
    assert "The living map now fits on one page." in str(first_after["content"])
    assert "Next page" not in str(first_after["content"])
    retired = _latest_page(client, continuation)
    assert "This page is no longer part of the document." in str(retired["content"])
    stored_pages = await store.list_pages()
    assert {(page.page_index, page.path) for page in stored_pages} == {(0, first.path)}


@pytest.mark.asyncio
async def test_env_telegraph_paths_override_stored_pages(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, sessions, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        "# Yuko architecture\n\nStored page.\n",
        encoding="utf-8",
    )
    store = PostgresTelegraphDocsRepository(sessions)
    await store.save_access_token("stored-token")
    await store.save_page(
        TelegraphDocsPage(
            doc_id="architecture",
            language="en",
            page_index=0,
            path="Stored-Arch-Path",
            url="https://telegra.ph/Stored-Arch-Path",
        )
    )
    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", "configured-token")
    monkeypatch.setenv("TELEGRAPH_DOCS_PATH", "Stable-Arch-Path")
    configured = ConfigLoader.from_environment(_env_file=None)
    client = FakeTelegraph()
    client.pages["Stable-Arch-Path"] = {"title": "Yuko architecture", "content": ["old"]}
    docs = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )

    result = await docs.publish("architecture")

    assert result.mode == "edit"
    assert result.path == "Stable-Arch-Path"
    assert client.accounts == 0
    assert client.edited[0]["access_token"] == "configured-token"
    assert client.edited[0]["path"] == "Stable-Arch-Path"
    assert await store.get_access_token() == "configured-token"
    stored = await store.list_pages()
    assert stored[0].path == "Stable-Arch-Path"


@pytest.mark.asyncio
async def test_env_first_page_does_not_keep_stored_continuations(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, sessions, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        _oversized_markdown(
            "Yuko architecture",
            "Section",
            "The living map keeps this accurate sentence. ",
        ),
        encoding="utf-8",
    )
    store = PostgresTelegraphDocsRepository(sessions)
    await store.save_access_token("configured-token")
    await store.save_page(
        TelegraphDocsPage(
            doc_id="architecture",
            language="en",
            page_index=0,
            path="Stored-Arch-Path",
            url="https://telegra.ph/Stored-Arch-Path",
        )
    )
    await store.save_page(
        TelegraphDocsPage(
            doc_id="architecture",
            language="en",
            page_index=1,
            path="Stored-Arch-2",
            url="https://telegra.ph/Stored-Arch-2",
        )
    )
    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", "configured-token")
    monkeypatch.setenv("TELEGRAPH_DOCS_PATH", "Stable-Arch-Path")
    configured = ConfigLoader.from_environment(_env_file=None)
    client = FakeTelegraph()
    client.pages["Stable-Arch-Path"] = {
        "title": "Yuko architecture",
        "content": [
            {
                "tag": "p",
                "children": [
                    {
                        "tag": "a",
                        "attrs": {"href": "https://telegra.ph/Stable-Arch-2"},
                        "children": ["Next page"],
                    }
                ],
            }
        ],
    }
    client.pages["Stable-Arch-2"] = {
        "title": "Yuko architecture (2/2)",
        "content": [
            {
                "tag": "p",
                "children": [
                    {
                        "tag": "a",
                        "attrs": {"href": "https://telegra.ph/Stable-Arch-Path"},
                        "children": ["Previous page"],
                    }
                ],
            }
        ],
    }
    docs = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )

    result = await docs.publish("architecture")

    assert result.path == "Stable-Arch-Path"
    edited_paths = {item["path"] for item in client.edited}
    assert "Stable-Arch-2" in edited_paths
    assert "Stored-Arch-2" not in edited_paths
    stored = {
        (page.page_index, page.path)
        for page in await store.list_pages()
        if page.doc_id == "architecture"
    }
    assert (0, "Stable-Arch-Path") in stored
    assert (1, "Stable-Arch-2") in stored
    assert (1, "Stored-Arch-2") not in stored


@pytest.mark.asyncio
async def test_bad_env_token_does_not_replace_stored_account(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, sessions, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        "# Yuko architecture\n\nStored page.\n",
        encoding="utf-8",
    )
    store = PostgresTelegraphDocsRepository(sessions)
    client = FakeTelegraph()
    client.strict_token = True
    first_process = DocsPublishService(
        settings, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )
    first = await first_process.publish("architecture")
    assert await store.get_access_token() == client.token

    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", "bad-token")
    configured = ConfigLoader.from_environment(_env_file=None)
    broken = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )
    with pytest.raises(TelegraphError):
        await broken.publish("architecture")
    assert await store.get_access_token() == client.token

    monkeypatch.delenv("TELEGRAPH_ACCESS_TOKEN", raising=False)
    restarted = DocsPublishService(
        settings, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )
    created_before_restart = len(client.created)
    again = await restarted.publish("architecture")

    assert again.path == first.path
    assert again.mode == "edit"
    assert client.accounts == 1
    assert len(client.created) == created_before_restart
    assert await store.get_access_token() == client.token


@pytest.mark.asyncio
async def test_failed_env_override_keeps_stored_chain(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, sessions, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        _oversized_markdown(
            "Yuko architecture",
            "Section",
            "The living map keeps this accurate sentence. ",
        ),
        encoding="utf-8",
    )
    store = PostgresTelegraphDocsRepository(sessions)
    client = FakeTelegraph()
    first_process = DocsPublishService(
        settings, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )
    first = await first_process.publish("architecture")
    continuation = next_continuation_path(
        _latest_page(client, first.path)["content"], language="en"
    )
    assert continuation
    stored_before = {
        (page.page_index, page.path)
        for page in await store.list_pages()
        if page.doc_id == "architecture"
    }

    monkeypatch.setenv("TELEGRAPH_DOCS_PATH", "Stable-Arch-Path")
    configured = ConfigLoader.from_environment(_env_file=None)
    client.pages["Stable-Arch-Path"] = {
        "title": "Yuko architecture",
        "content": [
            {
                "tag": "p",
                "children": [
                    {
                        "tag": "a",
                        "attrs": {"href": "https://telegra.ph/Stable-Arch-2"},
                        "children": ["Next page"],
                    }
                ],
            }
        ],
    }
    client.pages["Stable-Arch-2"] = {
        "title": "Yuko architecture (2/2)",
        "content": [
            {
                "tag": "p",
                "children": [
                    {
                        "tag": "a",
                        "attrs": {"href": "https://telegra.ph/Stable-Arch-Path"},
                        "children": ["Previous page"],
                    }
                ],
            }
        ],
    }
    client.fail_edit_paths.update({"Stable-Arch-Path", "Stable-Arch-2"})
    client.fail_create = True
    broken = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )
    with pytest.raises(TelegraphError):
        await broken.publish("architecture")
    stored_after_failure = {
        (page.page_index, page.path)
        for page in await store.list_pages()
        if page.doc_id == "architecture"
    }
    assert stored_after_failure == stored_before

    monkeypatch.delenv("TELEGRAPH_DOCS_PATH", raising=False)
    client.fail_edit_paths.clear()
    client.fail_create = False
    restarted = DocsPublishService(
        settings, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )
    created_before_restart = len(client.created)
    again = await restarted.publish("architecture")

    assert again.path == first.path
    assert again.mode == "edit"
    assert len(client.created) == created_before_restart
    edited_paths = {item["path"] for item in client.edited}
    assert continuation in edited_paths
    assert "Stable-Arch-2" not in edited_paths


@pytest.mark.asyncio
async def test_partial_publish_stores_confirmed_env_token(
    monkeypatch: pytest.MonkeyPatch, settings: ConfigLoader, sessions, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        _oversized_markdown(
            "Yuko architecture",
            "Section",
            "The living map keeps this accurate sentence. ",
        ),
        encoding="utf-8",
    )
    store = PostgresTelegraphDocsRepository(sessions)
    client = FakeTelegraph()
    client.strict_token = True
    monkeypatch.setenv("TELEGRAPH_ACCESS_TOKEN", client.token)
    configured = ConfigLoader.from_environment(_env_file=None)
    client.fail_create_after = 1
    docs = DocsPublishService(
        configured, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )
    with pytest.raises(TelegraphError):
        await docs.publish("architecture")
    assert await store.get_access_token() == client.token
    stored_pages = await store.list_pages()
    assert stored_pages

    monkeypatch.delenv("TELEGRAPH_ACCESS_TOKEN", raising=False)
    client.fail_create_after = None
    restarted = DocsPublishService(
        settings, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )
    accounts_before_restart = client.accounts
    result = await restarted.publish("architecture")

    assert result.mode in {"edit", "create"}
    assert client.accounts == accounts_before_restart
    assert await store.get_access_token() == client.token
    assert any(item["access_token"] == client.token for item in client.edited + client.created)


@pytest.mark.asyncio
async def test_token_store_failure_does_not_log_access_token(
    settings: ConfigLoader, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        "# Yuko architecture\n\nStored page.\n",
        encoding="utf-8",
    )
    secret = "tok-secret-do-not-log"
    client = FakeTelegraph()
    client.token = secret
    docs = DocsPublishService(
        settings,
        client,
        repo_root=tmp_path,
        diagrams=_NoDiagrams(),
        store=_FailingTokenStore(),
    )

    with caplog.at_level(logging.INFO), pytest.raises(TelegraphError) as raised:
        await docs.publish("architecture")

    assert secret not in caplog.text
    assert secret not in str(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__ is True


class _TokenSaveFails:
    def __init__(self, inner: PostgresTelegraphDocsRepository) -> None:
        self._inner = inner

    async def get_access_token(self) -> str | None:
        return await self._inner.get_access_token()

    async def save_access_token(self, access_token: str) -> None:
        raise RuntimeError("token store unavailable")

    async def list_pages(self) -> list[TelegraphDocsPage]:
        return await self._inner.list_pages()

    async def save_page(self, page: TelegraphDocsPage) -> None:
        await self._inner.save_page(page)

    async def delete_page(self, *, doc_id: str, language: str, page_index: int) -> None:
        await self._inner.delete_page(doc_id=doc_id, language=language, page_index=page_index)


@pytest.mark.asyncio
async def test_token_store_failure_after_edit_does_not_create_replacement_page(
    settings: ConfigLoader, sessions, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        "# Yuko architecture\n\nStored page.\n",
        encoding="utf-8",
    )
    inner = PostgresTelegraphDocsRepository(sessions)
    client = FakeTelegraph()
    first = await DocsPublishService(
        settings, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=inner
    ).publish("architecture")
    created_after_first = len(client.created)
    store = _TokenSaveFails(inner)
    docs = DocsPublishService(
        settings, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )

    with pytest.raises(TelegraphError, match="could not store Telegraph account"):
        await docs.publish("architecture")

    assert len(client.created) == created_after_first
    assert client.edited[-1]["path"] == first.path


@pytest.mark.asyncio
async def test_restart_keeps_stored_replacement_continuation(
    settings: ConfigLoader, sessions, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        _oversized_markdown(
            "Yuko architecture",
            "Section",
            "The living map keeps this accurate sentence. ",
        ),
        encoding="utf-8",
    )
    store = PostgresTelegraphDocsRepository(sessions)
    client = FakeTelegraph()
    first_process = DocsPublishService(
        settings, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )
    first = await first_process.publish("architecture")
    continuation = next_continuation_path(
        _latest_page(client, first.path)["content"], language="en"
    )
    assert continuation
    client.fail_edit_paths.update({continuation, first.path})
    original_create = client.create_page
    creates_left = {"n": 1}

    async def create_one_replacement(**kwargs):
        if creates_left["n"] <= 0:
            raise TelegraphError("CREATE_FAILED")
        creates_left["n"] -= 1
        return await original_create(**kwargs)

    client.create_page = create_one_replacement
    with pytest.raises(TelegraphError):
        await first_process.publish("architecture")
    replacement = next(
        item["path"] for item in client.created if item["path"] not in {first.path, continuation}
    )
    stored_after_failure = {
        (page.page_index, page.path)
        for page in await store.list_pages()
        if page.doc_id == "architecture"
    }
    assert (1, replacement) in stored_after_failure
    assert f"https://telegra.ph/{continuation}" in str(
        _latest_page(client, first.path)["content"]
    )

    client.fail_edit_paths.clear()
    client.create_page = original_create
    restarted = DocsPublishService(
        settings, client, repo_root=tmp_path, diagrams=_NoDiagrams(), store=store
    )
    created_before_restart = len(client.created)
    again = await restarted.publish("architecture")

    assert again.path == first.path
    assert len(client.created) == created_before_restart
    first_after = _latest_page(client, again.path)
    assert f"https://telegra.ph/{replacement}" in str(first_after["content"])
    assert f"https://telegra.ph/{continuation}" not in str(first_after["content"])
    stored_after_restart = {
        (page.page_index, page.path)
        for page in await store.list_pages()
        if page.doc_id == "architecture"
    }
    assert (1, replacement) in stored_after_restart
