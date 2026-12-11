"""Sticker packs loaded from data. Reply logic asks for a mood, not a file id."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

DEFAULT_CATALOG = Path(__file__).resolve().parents[1] / "data" / "stickers.json"
STICKER_COOLDOWN_SECONDS = 120


@dataclass(frozen=True, slots=True)
class Sticker:
    mood: str
    file_id: str
    pack: str


class StickerCatalog:
    def __init__(self, packs: list[dict], default_pack: str) -> None:
        self.default_pack = default_pack
        self._by_pack: dict[str, dict[str, str]] = {}
        self._order: list[str] = []
        for pack in packs:
            name = str(pack["name"])
            self._order.append(name)
            moods: dict[str, str] = {}
            for item in pack.get("stickers", []):
                moods[str(item["mood"])] = str(item["file_id"])
            self._by_pack[name] = moods

    @classmethod
    def load(cls, override_path: str | None = None) -> StickerCatalog:
        path = Path(override_path) if override_path else DEFAULT_CATALOG
        payload = json.loads(path.read_text(encoding="utf-8"))
        return cls(list(payload.get("packs") or []), str(payload.get("default_pack") or ""))

    def moods(self) -> tuple[str, ...]:
        seen: list[str] = []
        for name in self._order:
            for mood in self._by_pack.get(name, {}):
                if mood not in seen:
                    seen.append(mood)
        return tuple(seen)

    def file_id_for(self, mood: str | None) -> str | None:
        if not mood:
            return None
        preferred = self._by_pack.get(self.default_pack, {})
        if mood in preferred:
            return preferred[mood]
        for name in self._order:
            found = self._by_pack.get(name, {}).get(mood)
            if found:
                return found
        return None


class StickerCooldown:
    """Per-chat sticker cooldown kept in process memory for one instance."""

    def __init__(self, cooldown_seconds: int = STICKER_COOLDOWN_SECONDS) -> None:
        self._cooldown = timedelta(seconds=cooldown_seconds)
        self._last: dict[int, datetime] = {}

    def allow(self, chat_id: int, *, now: datetime | None = None) -> bool:
        current = now or datetime.now()
        last = self._last.get(chat_id)
        if last is None or current - last > self._cooldown:
            self._last[chat_id] = current
            return True
        return False
