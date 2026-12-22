"""Public /docs: Markdown→Telegraph publish."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from yuko.integrations.telegraph import TelegraphAccount, TelegraphError, TelegraphPage
from yuko.services.docs_markdown import markdown_title_and_nodes
from yuko.services.docs_mermaid import extract_mermaid_blocks, mermaid_digest
from yuko.services.docs_publish import DOC_CATALOG, DocsPublishService, REPO_ROOT
from yuko.settings import ConfigLoader


def test_doc_catalog_files_exist_on_disk() -> None:
    """Runtime /docs and /capabilities read these paths; the Docker image must ship the same tree."""
    assert DOC_CATALOG["architecture"] == Path("docs/architecture.md")
    assert DOC_CATALOG["capabilities"] == Path("docs/capabilities.md")
    for doc_id, relative in DOC_CATALOG.items():
        path = (REPO_ROOT / relative).resolve()
        assert path.is_file(), f"{doc_id}: missing {relative} under {REPO_ROOT}"
        assert path.stat().st_size > 0, f"{doc_id}: empty {relative}"


class _NoDiagrams:
    async def telegraph_urls(self, markdown: str) -> dict[str, str]:
        return {}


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
        self.fail_edit = False
        self.token = "tok-test"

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
        if self.fail_edit:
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
        return TelegraphPage(path=path, url=f"https://telegra.ph/{path}", title=title)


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


def test_capabilities_telegraph_payload_stays_under_64kb() -> None:
    markdown = (REPO_ROOT / "docs" / "capabilities.md").read_text(encoding="utf-8")
    title, nodes = markdown_title_and_nodes(markdown)
    payload = json.dumps(nodes, ensure_ascii=False).encode("utf-8")
    assert title.startswith("Yuko capabilities")
    assert payload
    assert len(payload) < 64 * 1024
    assert "/capabilities" in markdown
    assert "/taro" in markdown
    assert "tarot spread" in markdown
    assert "розклади карти таро" in markdown.lower()


def test_architecture_telegraph_payload_stays_under_64kb() -> None:
    markdown = (REPO_ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    blocks = extract_mermaid_blocks(markdown)
    urls = {
        block.digest: f"https://mermaid.ink/img/{block.digest}?type=png"
        for block in blocks
    }
    _title, nodes = markdown_title_and_nodes(markdown, diagram_urls=urls)
    payload = json.dumps(nodes, ensure_ascii=False).encode("utf-8")
    assert len(payload) < 64 * 1024
    figures = [node for node in nodes if isinstance(node, dict) and node.get("tag") == "figure"]
    assert len(figures) == 3
    assert not any(
        isinstance(node, dict)
        and node.get("tag") == "pre"
        and "flowchart" in str(node.get("children"))
        for node in nodes
    )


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
    (tmp_path / "docs" / "capabilities.md").write_text(
        "# Yuko capabilities\n\nOpen with /capabilities.\n",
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
    assert "Open with /capabilities" in str(client.edited[1]["content"])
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
    (tmp_path / "docs" / "capabilities.md").write_text(
        "# Yuko capabilities\n\nLive list.\n",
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
    assert "Live list" in str(client.created[0]["content"])
