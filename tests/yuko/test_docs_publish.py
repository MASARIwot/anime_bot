"""Support /docs: Markdown→Telegraph publish + Support gating."""

from __future__ import annotations

from pathlib import Path

import pytest

from yuko.integrations.telegraph import TelegraphAccount, TelegraphError, TelegraphPage
from yuko.services.docs_markdown import markdown_title_and_nodes
from yuko.services.docs_publish import DOC_CATALOG, DocsPublishService, REPO_ROOT
from yuko.settings import ConfigLoader


def test_doc_catalog_files_exist_on_disk() -> None:
    """Runtime /docs reads these paths; the Docker image must ship the same tree."""
    assert DOC_CATALOG, "DOC_CATALOG must list at least one Support doc"
    for doc_id, relative in DOC_CATALOG.items():
        path = (REPO_ROOT / relative).resolve()
        assert path.is_file(), f"{doc_id}: missing {relative} under {REPO_ROOT}"
        assert path.stat().st_size > 0, f"{doc_id}: empty {relative}"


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


@pytest.mark.asyncio
async def test_docs_gated_to_support_admins(settings: ConfigLoader, tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text("# Arch\n\nBody.\n", encoding="utf-8")
    docs = DocsPublishService(settings, FakeTelegraph(), repo_root=tmp_path)
    admin = settings.admin_ids[0]
    assert docs.allowed(user_id=admin, chat_id=settings.moderation_chat_id)
    assert not docs.allowed(user_id=admin, chat_id=settings.maintenance_chat_id)
    assert not docs.allowed(user_id=999999, chat_id=settings.moderation_chat_id)


@pytest.mark.asyncio
async def test_publish_reads_disk_and_creates(settings: ConfigLoader, tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text(
        "# Yuko architecture\n\nFresh from disk.\n",
        encoding="utf-8",
    )
    client = FakeTelegraph()
    docs = DocsPublishService(settings, client, repo_root=tmp_path)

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
    docs = DocsPublishService(configured, client, repo_root=tmp_path)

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
    docs = DocsPublishService(configured, client, repo_root=tmp_path)

    result = await docs.publish()
    assert result.mode == "create"
    assert len(client.edited) == 0
    assert len(client.created) == 1
