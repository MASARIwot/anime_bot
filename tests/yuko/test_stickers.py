"""Sticker catalog moods, aliases, events, and getStickerSet dump resolve."""

from __future__ import annotations

import json
from pathlib import Path

from yuko.services.moderation import NUDGE_STICKER_MOOD
from yuko.services.stickers import (
    TELEGRAM_SET_NAME,
    StickerCatalog,
    apply_sticker_set_dump,
    extract_sticker_set,
)


CORE_MOODS = {
    "greeting",
    "shy",
    "scared",
    "sad",
    "kso",
    "celebrate",
    "tease",
    "confused",
    "think",
    "kiss",
    "love",
    "food",
    "music",
    "gift",
    "wow",
    "warn-light",
    "happy",
}


def test_catalog_maps_yuko_chan_core_moods() -> None:
    catalog = StickerCatalog.load()
    assert catalog.telegram_set == TELEGRAM_SET_NAME
    moods = set(catalog.moods())
    assert CORE_MOODS <= moods
    # Every non-alias mood has a file_id; think aliases to confused.
    assert catalog.file_id_for("think") == catalog.file_id_for("confused")
    for mood in CORE_MOODS - {"think"}:
        assert catalog.file_id_for(mood), mood
    assert catalog.file_id_for("unknown-mood") is None


def test_event_and_cafe_mod_selection() -> None:
    catalog = StickerCatalog.load()
    assert catalog.event_mood("nudge") == "warn-light"
    assert catalog.event_mood("idea") == "shy"
    assert catalog.event_mood("start") == "greeting"
    assert catalog.event_mood("opt_in") == "soft-smile"
    assert catalog.event_mood("idea_win") == "celebrate"
    assert set(catalog.cafe_mod_moods()) == {"shy", "warn-light", "clown"}
    assert catalog.pick_cafe_mod_mood(NUDGE_STICKER_MOOD) == "warn-light"
    assert catalog.pick_cafe_mod_mood("clown") == "clown"
    assert catalog.pick_cafe_mod_mood("shy") == "shy"
    assert catalog.pick_cafe_mod_mood("kso") == "warn-light"
    assert NUDGE_STICKER_MOOD == "warn-light"
    assert NUDGE_STICKER_MOOD in catalog.cafe_mod_moods()
    assert "scared" not in catalog.cafe_mod_moods()


def test_mood_guides_cover_mapped_stickers() -> None:
    catalog = StickerCatalog.load()
    guide = catalog.mood_guide()
    for mood in catalog.moods():
        if catalog.file_id_for(mood) or mood == "think":
            assert mood in guide, mood
            assert guide[mood].strip()


def test_apply_dump_remaps_by_unique_id(tmp_path: Path) -> None:
    catalog = StickerCatalog.load()
    dump = {
        "set_name": "Yuko_chan",
        "stickers": [
            {
                "emoji": "👋",
                "file_id": "NEW-GREETING",
                "file_unique_id": catalog.unique_id_for("greeting"),
            },
            {
                "emoji": "😕",
                "file_id": "NEW-CONFUSED",
                "file_unique_id": catalog.unique_id_for("confused"),
            },
        ],
    }
    updated = apply_sticker_set_dump(catalog, dump)
    assert updated.file_id_for("greeting") == "NEW-GREETING"
    assert updated.file_id_for("confused") == "NEW-CONFUSED"
    assert updated.file_id_for("think") == "NEW-CONFUSED"
    # Unmatched moods keep prior file_ids.
    assert updated.file_id_for("shy") == catalog.file_id_for("shy")


def test_apply_dump_falls_back_to_emoji() -> None:
    catalog = StickerCatalog.from_payload(
        {
            "default_pack": "yuko-chan",
            "telegram_set": "Yuko_chan",
            "packs": [
                {
                    "name": "yuko-chan",
                    "stickers": [
                        {"mood": "wow", "emoji": "😮", "alias": "happy"},
                        {"mood": "happy", "file_id": "OLD", "emoji": "😃"},
                    ],
                }
            ],
            "events": {},
        }
    )
    dump = {
        "name": "Yuko_chan",
        "stickers": [{"emoji": "😮", "file_id": "WOW-FILE", "file_unique_id": "u1"}],
    }
    updated = apply_sticker_set_dump(catalog, dump)
    assert updated.file_id_for("wow") == "WOW-FILE"
    assert updated.unique_id_for("wow") == "u1"


def test_extract_sticker_set_accepts_project_dump() -> None:
    dump_path = Path("/cursor/stores/self/internal/yuko-chan-sticker-set.json")
    if not dump_path.is_file():
        dump_path = Path(
            "/cursor/stores/bc-1edfd7f7-1d68-48ec-aa8f-a20f592fea78/internal/yuko-chan-sticker-set.json"
        )
    if not dump_path.is_file():
        return
    payload = json.loads(dump_path.read_text(encoding="utf-8"))
    sticker_set = extract_sticker_set(payload)
    assert sticker_set["name"] == "Yuko_chan"
    assert len(sticker_set["stickers"]) == 29
    catalog = apply_sticker_set_dump(StickerCatalog.load(), payload)
    # All file-backed moods resolve after re-applying the same TEST dump.
    for mood in catalog.moods():
        if mood == "think":
            continue
        assert catalog.file_id_for(mood), mood
