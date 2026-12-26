"""Split Telegraph node lists so each published page stays under 64 KiB.

Telegraph accepts content JSON up to 65,536 UTF-8 bytes and rejects 65,537.
`/docs` and `/capabilities` keep the full source Markdown and publish as many
linked pages as the converted nodes need. Size is the UTF-8 JSON string the
Telegraph client sends, not the `\\uXXXX` escaped form.
"""

from __future__ import annotations

import json
from typing import Any

TelegraphNode = str | dict[str, Any]

TELEGRAPH_CONTENT_LIMIT = 64 * 1024
# Middle pages carry previous + next links; keep a little extra for JSON commas.
_NAV_RESERVE_SLACK = 32
_DUMMY_PAGE_URL = "https://telegra.ph/" + ("x" * 96)

_COPY: dict[str, dict[str, str]] = {
    "en": {
        "page": "Page {n} of {total}",
        "prev": "Previous page",
        "next": "Next page",
        "retired": "This page is no longer part of the document.",
        "open": "Open the current first page",
    },
    "uk": {
        "page": "Сторінка {n} з {total}",
        "prev": "Попередня сторінка",
        "next": "Наступна сторінка",
        "retired": "Ця сторінка більше не є частиною документа.",
        "open": "Відкрити поточну першу сторінку",
    },
}


def telegraph_payload_size(nodes: list[TelegraphNode]) -> int:
    """UTF-8 size of the content JSON string Telegraph counts for one page."""
    return len(json.dumps(nodes, ensure_ascii=False).encode("utf-8"))


def page_copy(language: str) -> dict[str, str]:
    return _COPY["uk"] if language == "uk" else _COPY["en"]


def continuation_title(title: str, page_index: int, page_count: int) -> str:
    """Keep the first-page title stable; number later pages."""
    if page_count <= 1 or page_index <= 0:
        return title[:256]
    suffix = f" ({page_index + 1}/{page_count})"
    return f"{title[: 256 - len(suffix)]}{suffix}"


def nav_nodes(
    *,
    language: str,
    page_index: int,
    page_count: int,
    prev_url: str | None,
    next_url: str | None,
) -> list[TelegraphNode]:
    if page_count <= 1:
        return []
    copy = page_copy(language)
    nodes: list[TelegraphNode] = [
        {"tag": "hr"},
        {
            "tag": "p",
            "children": [copy["page"].format(n=page_index + 1, total=page_count)],
        },
    ]
    links: list[TelegraphNode] = []
    if prev_url:
        links.append(_link(prev_url, copy["prev"]))
    if prev_url and next_url:
        links.append(" · ")
    if next_url:
        links.append(_link(next_url, copy["next"]))
    if links:
        nodes.append({"tag": "p", "children": links})
    return nodes


def retired_page_nodes(*, language: str, first_url: str) -> list[TelegraphNode]:
    copy = page_copy(language)
    return [
        {"tag": "p", "children": [copy["retired"]]},
        {"tag": "p", "children": [_link(first_url, copy["open"])]},
    ]


def split_telegraph_nodes(
    nodes: list[TelegraphNode],
    *,
    language: str = "en",
    limit: int = TELEGRAPH_CONTENT_LIMIT,
) -> list[list[TelegraphNode]]:
    """Pack nodes into pages whose content JSON stays strictly under ``limit``."""
    if not nodes:
        nodes = [{"tag": "p", "children": ["(empty document)"]}]
    if telegraph_payload_size(nodes) < limit:
        return [nodes]

    reserve = telegraph_payload_size(
        nav_nodes(
            language=language,
            page_index=1,
            page_count=99,
            prev_url=_DUMMY_PAGE_URL,
            next_url=_DUMMY_PAGE_URL,
        )
    ) + _NAV_RESERVE_SLACK
    budget = max(limit - reserve, 1024)
    pages: list[list[TelegraphNode]] = []
    current: list[TelegraphNode] = []
    for node in _nodes_within_budget(nodes, budget):
        if current and telegraph_payload_size([*current, node]) >= budget:
            pages.append(current)
            current = [node]
            continue
        current.append(node)
    if current:
        pages.append(current)
    return pages or [nodes]


def next_continuation_path(
    nodes: list[TelegraphNode] | None,
    *,
    language: str,
) -> str | None:
    """Return the Telegraph path linked as the next page, if the footer has one."""
    if not nodes:
        return None
    label = page_copy(language)["next"]
    href = _labeled_href(nodes, label)
    if not href:
        return None
    return telegraph_path_from_url(href)


def telegraph_path_from_url(url: str) -> str | None:
    """Extract a telegra.ph path from a public page URL or a bare path."""
    text = (url or "").strip()
    if not text:
        return None
    for prefix in (
        "https://telegra.ph/",
        "http://telegra.ph/",
        "https://www.telegra.ph/",
        "http://www.telegra.ph/",
    ):
        if text.startswith(prefix):
            path = text[len(prefix) :].split("?", 1)[0].split("#", 1)[0].strip("/")
            return path or None
    if "://" in text or text.startswith("/"):
        return None
    return text.split("?", 1)[0].split("#", 1)[0].strip("/") or None


def linked_page_nodes(
    chunks: list[list[TelegraphNode]],
    urls: list[str],
    *,
    language: str,
) -> list[list[TelegraphNode]]:
    """Return each chunk plus previous/next links. ``urls`` matches ``chunks``."""
    page_count = len(chunks)
    linked: list[list[TelegraphNode]] = []
    for index, chunk in enumerate(chunks):
        prev_url = urls[index - 1] if index > 0 else None
        next_url = urls[index + 1] if index + 1 < page_count else None
        linked.append(
            [
                *chunk,
                *nav_nodes(
                    language=language,
                    page_index=index,
                    page_count=page_count,
                    prev_url=prev_url,
                    next_url=next_url,
                ),
            ]
        )
    return linked


def _link(href: str, label: str) -> TelegraphNode:
    return {"tag": "a", "attrs": {"href": href}, "children": [label]}


def _labeled_href(nodes: list[Any], label: str) -> str | None:
    """Find the last matching footer link so body text cannot steal the chain."""
    found: str | None = None
    for node in nodes:
        href = _labeled_href_in_node(node, label)
        if href:
            found = href
    return found


def _labeled_href_in_node(node: Any, label: str) -> str | None:
    if not isinstance(node, dict):
        return None
    found: str | None = None
    if str(node.get("tag") or "") == "a":
        href = str((node.get("attrs") or {}).get("href") or "").strip()
        if href and _plain_text(node.get("children")) == label:
            found = href
    children = node.get("children")
    if isinstance(children, list):
        nested = _labeled_href(children, label)
        if nested:
            found = nested
    return found


def _nodes_within_budget(nodes: list[TelegraphNode], budget: int) -> list[TelegraphNode]:
    fitted: list[TelegraphNode] = []
    for node in nodes:
        if telegraph_payload_size([node]) < budget:
            fitted.append(node)
            continue
        fitted.extend(_split_oversized_node(node, budget))
    return fitted


def _split_oversized_node(node: TelegraphNode, budget: int) -> list[TelegraphNode]:
    if isinstance(node, str):
        return _split_text_node({"tag": "p", "children": [node]}, budget)
    tag = str(node.get("tag") or "")
    children = node.get("children")
    if tag in {"ul", "ol"} and isinstance(children, list) and children:
        return _split_list_node(node, budget)
    if tag in {"p", "pre", "blockquote", "h3", "h4", "aside"}:
        return _split_text_node(node, budget)
    # A figure or unknown node that is already over the budget cannot be published.
    raise ValueError(f"Telegraph node exceeds the page budget: {tag or type(node).__name__}")


def _split_list_node(node: dict[str, Any], budget: int) -> list[TelegraphNode]:
    tag = str(node.get("tag") or "ul")
    children = list(node.get("children") or [])
    pages: list[TelegraphNode] = []
    current: list[Any] = []
    for child in children:
        candidate = {"tag": tag, "children": [*current, child]}
        if current and telegraph_payload_size([candidate]) >= budget:
            pages.append({"tag": tag, "children": current})
            current = [child]
            if telegraph_payload_size([{"tag": tag, "children": current}]) >= budget:
                pages.extend(_split_oversized_node(child, budget))
                current = []
            continue
        current.append(child)
    if current:
        pages.append({"tag": tag, "children": current})
    return pages


def _split_text_node(node: dict[str, Any], budget: int) -> list[TelegraphNode]:
    tag = str(node.get("tag") or "p")
    text = _plain_text(node.get("children"))
    if not text:
        return [node]
    pieces: list[TelegraphNode] = []
    start = 0
    while start < len(text):
        low, high = 1, len(text) - start
        fit = 0
        while low <= high:
            mid = (low + high) // 2
            candidate = {"tag": tag, "children": [text[start : start + mid]]}
            if telegraph_payload_size([candidate]) < budget:
                fit = mid
                low = mid + 1
            else:
                high = mid - 1
        if fit <= 0:
            raise ValueError("Telegraph text node cannot fit on a page")
        pieces.append({"tag": tag, "children": [text[start : start + fit]]})
        start += fit
    return pieces


def _plain_text(children: Any) -> str:
    if children is None:
        return ""
    if isinstance(children, str):
        return children
    if not isinstance(children, list):
        return str(children)
    parts: list[str] = []
    for child in children:
        if isinstance(child, str):
            parts.append(child)
        elif isinstance(child, dict):
            parts.append(_plain_text(child.get("children")))
    return "".join(parts)
