"""Convert repo Markdown into Telegraph Node arrays (no third-party Markdown lib).

Telegraph allows only a small tag set (h3/h4, not h1/h2; no tables). Tables become
``pre`` blocks so architecture.md stays readable. Mermaid fences become
``figure``/``img`` nodes when a public PNG URL is supplied; otherwise they stay
``pre`` so the source is still visible.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from yuko.services.docs_mermaid import mermaid_digest

TelegraphNode = str | dict[str, Any]

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_UL = re.compile(r"^(\s*)([-*+])\s+(.*)$")
_OL = re.compile(r"^(\s*)(\d+)[.)]\s+(.*)$")
_FENCE = re.compile(r"^```(\w*)\s*$")
_HR = re.compile(r"^(\*{3,}|-{3,}|_{3,})\s*$")
_TABLE_SEP = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?\s*$")
_INLINE = re.compile(
    r"(`[^`]+`)"
    r"|(\*\*[^*]+\*\*)"
    r"|(__[^_]+__)"
    r"|(\*[^*]+\*)"
    r"|(_[^_]+_)"
    r"|(\[[^\]]+\]\([^)]+\))"
)


def markdown_title_and_nodes(
    markdown: str,
    *,
    fallback_title: str = "Docs",
    diagram_urls: Mapping[str, str] | None = None,
) -> tuple[str, list[TelegraphNode]]:
    """Return (page title, Telegraph content nodes) for ``createPage`` / ``editPage``."""
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    title = fallback_title
    body_start = 0
    for index, line in enumerate(lines):
        match = _HEADING.match(line.strip())
        if match and len(match.group(1)) == 1:
            title = _strip_inline_markers(match.group(2)).strip() or fallback_title
            body_start = index + 1
            break

    nodes = _parse_blocks(lines[body_start:], diagram_urls=diagram_urls or {})
    if not nodes:
        nodes = [{"tag": "p", "children": ["(empty document)"]}]
    # Telegraph content limit ~64KB; keep a safety trim on node count via JSON size later.
    return title[:256], nodes


def _parse_blocks(
    lines: list[str],
    *,
    diagram_urls: Mapping[str, str],
) -> list[TelegraphNode]:
    nodes: list[TelegraphNode] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if not stripped:
            index += 1
            continue

        fence = _FENCE.match(stripped)
        if fence:
            language = (fence.group(1) or "").lower()
            code_lines: list[str] = []
            index += 1
            while index < len(lines) and not _FENCE.match(lines[index].strip()):
                code_lines.append(lines[index])
                index += 1
            if index < len(lines):
                index += 1
            source = "\n".join(code_lines)
            image_url = ""
            if language == "mermaid":
                image_url = (diagram_urls.get(mermaid_digest(source)) or "").strip()
            if image_url.startswith("https://"):
                nodes.append(_diagram_figure(image_url))
            else:
                nodes.append({"tag": "pre", "children": [source or " "]})
            continue

        if _HR.match(stripped):
            nodes.append({"tag": "hr"})
            index += 1
            continue

        heading = _HEADING.match(stripped)
        if heading:
            level = len(heading.group(1))
            tag = "h3" if level <= 2 else "h4"
            nodes.append({"tag": tag, "children": _inline(heading.group(2).strip())})
            index += 1
            continue

        if stripped.startswith("|") and "|" in stripped[1:]:
            table_lines = [stripped]
            index += 1
            while index < len(lines) and lines[index].strip().startswith("|"):
                table_lines.append(lines[index].strip())
                index += 1
            nodes.append(_table_as_pre(table_lines))
            continue

        ul = _UL.match(line)
        if ul:
            items, index = _collect_list(lines, index, ordered=False)
            nodes.append({"tag": "ul", "children": items})
            continue

        ol = _OL.match(line)
        if ol:
            items, index = _collect_list(lines, index, ordered=True)
            nodes.append({"tag": "ol", "children": items})
            continue

        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while index < len(lines) and lines[index].strip().startswith(">"):
                quote_lines.append(re.sub(r"^>\s?", "", lines[index].strip()))
                index += 1
            nodes.append(
                {
                    "tag": "blockquote",
                    "children": _inline(" ".join(part for part in quote_lines if part)),
                }
            )
            continue

        para_lines = [stripped]
        index += 1
        while index < len(lines):
            nxt = lines[index]
            nxt_stripped = nxt.strip()
            if not nxt_stripped:
                break
            if (
                _HEADING.match(nxt_stripped)
                or _FENCE.match(nxt_stripped)
                or _HR.match(nxt_stripped)
                or _UL.match(nxt)
                or _OL.match(nxt)
                or nxt_stripped.startswith(">")
                or (nxt_stripped.startswith("|") and "|" in nxt_stripped[1:])
            ):
                break
            para_lines.append(nxt_stripped)
            index += 1
        nodes.append({"tag": "p", "children": _inline(" ".join(para_lines))})

    return nodes


def _collect_list(
    lines: list[str], start: int, *, ordered: bool
) -> tuple[list[TelegraphNode], int]:
    items: list[TelegraphNode] = []
    index = start
    pattern = _OL if ordered else _UL
    while index < len(lines):
        match = pattern.match(lines[index])
        if not match:
            break
        text = match.group(3).strip()
        index += 1
        while index < len(lines):
            cont = lines[index]
            if not cont.strip():
                break
            if pattern.match(cont) or _HEADING.match(cont.strip()) or _FENCE.match(cont.strip()):
                break
            if cont.startswith("  ") or cont.startswith("\t"):
                text = f"{text} {cont.strip()}"
                index += 1
                continue
            break
        items.append({"tag": "li", "children": _inline(text)})
    return items, index


def _diagram_figure(image_url: str) -> TelegraphNode:
    return {
        "tag": "figure",
        "children": [{"tag": "img", "attrs": {"src": image_url}}],
    }


def _table_as_pre(table_lines: list[str]) -> TelegraphNode:
    rows: list[str] = []
    for line in table_lines:
        if _TABLE_SEP.match(line):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        rows.append(" | ".join(_strip_inline_markers(cell) for cell in cells if cell is not None))
    return {"tag": "pre", "children": ["\n".join(rows) or " "]}


def _inline(text: str) -> list[TelegraphNode]:
    if not text:
        return [""]
    nodes: list[TelegraphNode] = []
    pos = 0
    for match in _INLINE.finditer(text):
        if match.start() > pos:
            nodes.append(text[pos : match.start()])
        token = match.group(0)
        if token.startswith("`") and token.endswith("`"):
            nodes.append({"tag": "code", "children": [token[1:-1]]})
        elif token.startswith("**") or token.startswith("__"):
            nodes.append({"tag": "strong", "children": [token[2:-2]]})
        elif token.startswith("*") or token.startswith("_"):
            nodes.append({"tag": "em", "children": [token[1:-1]]})
        elif token.startswith("["):
            link = re.match(r"\[([^\]]+)\]\(([^)]+)\)", token)
            if link:
                nodes.append(
                    {
                        "tag": "a",
                        "attrs": {"href": link.group(2)},
                        "children": [link.group(1)],
                    }
                )
            else:
                nodes.append(token)
        pos = match.end()
    if pos < len(text):
        nodes.append(text[pos:])
    return nodes or [""]


def _strip_inline_markers(text: str) -> str:
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"__([^_]+)__", r"\1", text)
    text = re.sub(r"\*([^*]+)\*", r"\1", text)
    text = re.sub(r"_([^_]+)_", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return text
