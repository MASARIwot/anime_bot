"""Franchise / game catalog value objects. No I/O."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    """One entity from a franchise catalog (character, weapon, show, …)."""

    franchise_id: str
    kind: str
    entity_id: str
    name: str
    summary: str
    image_url: str | None = None
    source_url: str | None = None
    attributes: Mapping[str, str] = field(default_factory=dict)

    def attribute(self, key: str, default: str = "") -> str:
        return str(self.attributes.get(key, default) or default)
