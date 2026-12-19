"""Steam store game facts. No I/O."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SteamGame:
    """One Steam store app resolved by name."""

    app_id: int
    name: str
    price: str
    platforms: tuple[str, ...]
    summary: str
    image_url: str | None = None
    source_url: str | None = None
    is_free: bool = False
