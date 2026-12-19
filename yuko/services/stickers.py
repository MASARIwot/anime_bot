"""Sticker packs loaded from data. Reply logic asks for a mood, not a file id.

Official pack: Yuko_chan (https://t.me/addstickers/Yuko_chan).
Telegram file_id values belong to one bot. TEST / production either:
  1. set STICKER_CATALOG_OVERRIDE to a catalog with that bot's file_ids, or
  2. run `python -m yuko.tools.resolve_stickers` with BOT_TOKEN (or a
     getStickerSet dump JSON) to refresh file_ids — matched by
     file_unique_id first, then mood emoji.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

DEFAULT_CATALOG = Path(__file__).resolve().parents[1] / "data" / "stickers.json"
STICKER_COOLDOWN_SECONDS = 120
TELEGRAM_SET_NAME = "Yuko_chan"

# Canonical event → mood keys (overridable via stickers.json "events").
DEFAULT_EVENTS: dict[str, str] = {
    "nudge": "warn-light",
    "idea": "shy",
    "idea_win": "celebrate",
    "start": "greeting",
    "opt_in": "soft-smile",
    "ack": "soft-smile",
}

# Café public auto-nudge may only use these moods (light-touch).
DEFAULT_CAFE_MOD_MOODS: tuple[str, ...] = ("shy", "warn-light", "clown")


@dataclass(frozen=True, slots=True)
class Sticker:
    mood: str
    file_id: str
    pack: str
    emoji: str | None = None
    guide: str | None = None
    alias: str | None = None
    file_unique_id: str | None = None


class StickerCatalog:
    def __init__(
        self,
        packs: list[dict],
        default_pack: str,
        *,
        telegram_set: str | None = None,
        events: dict[str, str] | None = None,
        cafe_mod_moods: list[str] | None = None,
        resolve_notes: dict[str, Any] | None = None,
    ) -> None:
        self.default_pack = default_pack
        self.telegram_set = telegram_set or TELEGRAM_SET_NAME
        self.resolve_notes = dict(resolve_notes or {})
        self._events = dict(DEFAULT_EVENTS)
        if events:
            self._events.update({str(k): str(v) for k, v in events.items()})
        if cafe_mod_moods:
            self._cafe_mod_moods = tuple(str(m) for m in cafe_mod_moods)
        else:
            self._cafe_mod_moods = DEFAULT_CAFE_MOD_MOODS
        self._by_pack: dict[str, dict[str, str]] = {}
        self._aliases: dict[str, str] = {}
        self._emoji: dict[str, str] = {}
        self._guide: dict[str, str] = {}
        self._unique: dict[str, str] = {}
        self._order: list[str] = []
        self._mood_order: list[str] = []
        for pack in packs:
            name = str(pack["name"])
            self._order.append(name)
            moods: dict[str, str] = {}
            for item in pack.get("stickers", []):
                mood = str(item["mood"])
                if mood not in self._mood_order:
                    self._mood_order.append(mood)
                if item.get("emoji"):
                    self._emoji[mood] = str(item["emoji"])
                if item.get("guide"):
                    self._guide[mood] = str(item["guide"])
                if item.get("file_unique_id"):
                    self._unique[mood] = str(item["file_unique_id"])
                alias = item.get("alias")
                file_id = item.get("file_id")
                if alias and not file_id:
                    self._aliases[mood] = str(alias)
                elif file_id:
                    moods[mood] = str(file_id)
                    self._aliases.pop(mood, None)
            self._by_pack[name] = moods

    @classmethod
    def load(cls, override_path: str | None = None) -> StickerCatalog:
        path = Path(override_path) if override_path else DEFAULT_CATALOG
        payload = json.loads(path.read_text(encoding="utf-8"))
        return cls.from_payload(payload)

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> StickerCatalog:
        return cls(
            list(payload.get("packs") or []),
            str(payload.get("default_pack") or ""),
            telegram_set=str(payload.get("telegram_set") or "") or None,
            events=dict(payload.get("events") or {}),
            cafe_mod_moods=list(payload.get("cafe_mod_moods") or []) or None,
            resolve_notes=dict(payload.get("resolve_notes") or {}),
        )

    def moods(self) -> tuple[str, ...]:
        return tuple(self._mood_order)

    def mood_guide(self) -> dict[str, str]:
        return dict(self._guide)

    def emoji_for(self, mood: str) -> str | None:
        return self._emoji.get(mood)

    def unique_id_for(self, mood: str) -> str | None:
        return self._unique.get(mood)

    def event_mood(self, event: str) -> str | None:
        """Resolve a named send-path event to a catalog mood."""
        mood = self._events.get(event)
        if not mood:
            return None
        return self.resolve_mood(mood)

    def cafe_mod_moods(self) -> tuple[str, ...]:
        return self._cafe_mod_moods

    def pick_cafe_mod_mood(self, preferred: str | None = None) -> str | None:
        """Café nudge sticker: preferred if allowed (shy/warn-light/clown), else event/default."""
        allowed = [m for m in self._cafe_mod_moods if m in self.moods() and self.file_id_for(m)]
        if not allowed:
            return None
        if preferred and preferred in allowed:
            return preferred
        event = self.event_mood("nudge")
        if event and event in allowed:
            return event
        return allowed[0]

    def resolve_mood(self, mood: str | None) -> str | None:
        """Follow alias chain to a mood that has (or should have) a file_id."""
        if not mood:
            return None
        seen: set[str] = set()
        current = mood
        while current in self._aliases and current not in seen:
            seen.add(current)
            current = self._aliases[current]
        return current

    def file_id_for(self, mood: str | None) -> str | None:
        if not mood:
            return None
        resolved = self.resolve_mood(mood)
        if not resolved:
            return None
        preferred = self._by_pack.get(self.default_pack, {})
        if resolved in preferred:
            return preferred[resolved]
        if mood in preferred:
            return preferred[mood]
        for name in self._order:
            found = self._by_pack.get(name, {}).get(resolved) or self._by_pack.get(name, {}).get(mood)
            if found:
                return found
        return None

    def to_payload(self) -> dict[str, Any]:
        packs: list[dict[str, Any]] = []
        for name in self._order:
            stickers: list[dict[str, Any]] = []
            pack_ids = self._by_pack.get(name, {})
            for mood in self._mood_order:
                entry: dict[str, Any] = {"mood": mood}
                if mood in pack_ids:
                    entry["file_id"] = pack_ids[mood]
                elif mood in self._aliases:
                    entry["alias"] = self._aliases[mood]
                if mood in self._unique:
                    entry["file_unique_id"] = self._unique[mood]
                if mood in self._emoji:
                    entry["emoji"] = self._emoji[mood]
                if mood in self._guide:
                    entry["guide"] = self._guide[mood]
                if "file_id" in entry or "alias" in entry or name == self.default_pack:
                    stickers.append(entry)
            packs.append(
                {
                    "name": name,
                    "telegram_set": self.telegram_set,
                    "stickers": stickers,
                }
            )
        payload: dict[str, Any] = {
            "default_pack": self.default_pack,
            "telegram_set": self.telegram_set,
            "packs": packs,
            "events": dict(self._events),
            "cafe_mod_moods": list(self._cafe_mod_moods),
        }
        if self.resolve_notes:
            payload["resolve_notes"] = dict(self.resolve_notes)
        return payload


def extract_sticker_set(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize a getStickerSet HTTP body, Project dump, or bare result."""
    if "result" in payload and isinstance(payload["result"], dict):
        return payload["result"]
    if "stickers" in payload:
        # Project dump uses set_name; Bot API uses name.
        if "name" not in payload and payload.get("set_name"):
            return {**payload, "name": payload["set_name"]}
        return payload
    raise ValueError("expected getStickerSet result with stickers[]")


def apply_sticker_set_dump(
    catalog: StickerCatalog,
    dump: dict[str, Any],
    *,
    prefer_unique: bool = True,
) -> StickerCatalog:
    """Fill catalog file_ids from a Telegram getStickerSet dump.

    Matching order per mood:
      1. file_unique_id (stable across bots)
      2. emoji (first unused sticker with that emoji)
      3. keep existing file_id / alias
    """
    sticker_set = extract_sticker_set(dump)
    set_name = str(sticker_set.get("name") or catalog.telegram_set)
    stickers = list(sticker_set.get("stickers") or [])

    by_unique: dict[str, str] = {}
    by_emoji: dict[str, list[tuple[str, str | None]]] = {}
    for item in stickers:
        emoji = str(item.get("emoji") or "")
        file_id = str(item.get("file_id") or "")
        unique = str(item.get("file_unique_id") or "") or None
        if not file_id:
            continue
        if unique:
            by_unique[unique] = file_id
        if emoji:
            by_emoji.setdefault(emoji, []).append((file_id, unique))

    used: set[str] = set()
    packs: list[dict] = []
    for name in catalog._order:
        entries: list[dict] = []
        for mood in catalog._mood_order:
            entry: dict[str, Any] = {"mood": mood}
            emoji = catalog._emoji.get(mood)
            guide = catalog._guide.get(mood)
            unique = catalog._unique.get(mood)
            if emoji:
                entry["emoji"] = emoji
            if guide:
                entry["guide"] = guide

            file_id = None
            matched_unique = unique
            if prefer_unique and unique and unique in by_unique:
                file_id = by_unique[unique]
            if file_id is None and emoji and emoji in by_emoji:
                for candidate_id, candidate_unique in by_emoji[emoji]:
                    if candidate_id in used:
                        continue
                    file_id = candidate_id
                    if candidate_unique:
                        matched_unique = candidate_unique
                    break
            if file_id is None:
                file_id = catalog._by_pack.get(name, {}).get(mood)

            if file_id:
                entry["file_id"] = file_id
                used.add(file_id)
                if matched_unique:
                    entry["file_unique_id"] = matched_unique
            elif mood in catalog._aliases:
                entry["alias"] = catalog._aliases[mood]
                if unique:
                    entry["file_unique_id"] = unique
            elif unique:
                entry["file_unique_id"] = unique
            entries.append(entry)
        packs.append({"name": name, "telegram_set": set_name, "stickers": entries})

    notes = dict(catalog.resolve_notes)
    notes["telegram_set"] = set_name
    notes["last_resolved_count"] = len(used)
    return StickerCatalog(
        packs,
        catalog.default_pack,
        telegram_set=set_name,
        events=dict(catalog._events),
        cafe_mod_moods=list(catalog._cafe_mod_moods),
        resolve_notes=notes,
    )


def write_catalog(path: Path, catalog: StickerCatalog) -> None:
    path.write_text(
        json.dumps(catalog.to_payload(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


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
