"""Stored Telegraph documentation pages."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TelegraphDocsPage:
    doc_id: str
    language: str
    page_index: int
    path: str
    url: str
