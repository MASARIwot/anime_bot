"""Extract Mermaid fences from repo Markdown.

GitHub keeps the fence source in ``docs/architecture.md``. Telegraph publish
replaces those fences with image nodes; this module only finds and fingerprints
the diagram text.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

_FENCE_OPEN = re.compile(r"^```(\w*)\s*$")


@dataclass(frozen=True, slots=True)
class MermaidBlock:
    source: str
    digest: str


def normalize_mermaid_source(source: str) -> str:
    text = source.replace("\r\n", "\n").replace("\r", "\n").strip()
    return text


def mermaid_digest(source: str) -> str:
    normalized = normalize_mermaid_source(source)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def extract_mermaid_blocks(markdown: str) -> list[MermaidBlock]:
    """Return Mermaid fences in document order. Non-mermaid fences are skipped."""
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[MermaidBlock] = []
    index = 0
    while index < len(lines):
        opened = _FENCE_OPEN.match(lines[index].strip())
        if not opened:
            index += 1
            continue
        language = (opened.group(1) or "").lower()
        index += 1
        body: list[str] = []
        while index < len(lines) and not _FENCE_OPEN.match(lines[index].strip()):
            body.append(lines[index])
            index += 1
        if index < len(lines):
            index += 1
        if language != "mermaid":
            continue
        source = normalize_mermaid_source("\n".join(body))
        if not source:
            continue
        blocks.append(MermaidBlock(source=source, digest=mermaid_digest(source)))
    return blocks
