"""Refresh sticker catalog file_ids from Telegram getStickerSet.

Examples:
  python -m yuko.tools.resolve_stickers --token "$BOT_TOKEN"
  python -m yuko.tools.resolve_stickers --dump path/to/yuko-chan-sticker-set.json
  python -m yuko.tools.resolve_stickers --dump dump.json --out yuko/data/stickers.json

file_ids are bot-scoped. Run this with the bot that will send stickers
(TEST or production), or pass a dump produced by that bot.

Pass the token on --token (not via env reads inside yuko/) so ConfigLoader
remains the only rewrite module that touches process environment.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

from yuko.services.stickers import (
    DEFAULT_CATALOG,
    TELEGRAM_SET_NAME,
    StickerCatalog,
    apply_sticker_set_dump,
    write_catalog,
)


def _fetch_sticker_set(token: str, set_name: str) -> dict:
    url = f"https://api.telegram.org/bot{token}/getStickerSet?name={set_name}"
    with urllib.request.urlopen(url, timeout=30) as response:  # noqa: S310 — Telegram API
        payload = json.loads(response.read().decode("utf-8"))
    if not payload.get("ok"):
        raise RuntimeError(payload.get("description") or "getStickerSet failed")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dump",
        type=Path,
        help="Path to a getStickerSet JSON dump (skips live Telegram fetch)",
    )
    parser.add_argument(
        "--token",
        help="Bot token for getStickerSet (required unless --dump is set)",
    )
    parser.add_argument(
        "--catalog",
        type=Path,
        default=DEFAULT_CATALOG,
        help="Input catalog JSON (default: yuko/data/stickers.json)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="Output path (default: overwrite --catalog)",
    )
    parser.add_argument(
        "--set-name",
        default=TELEGRAM_SET_NAME,
        help=f"Telegram sticker set name (default: {TELEGRAM_SET_NAME})",
    )
    args = parser.parse_args(argv)

    catalog = StickerCatalog.load(str(args.catalog))
    if args.dump:
        dump = json.loads(args.dump.read_text(encoding="utf-8"))
    else:
        token = (args.token or "").strip()
        if not token:
            print("--token required unless --dump is set", file=sys.stderr)
            return 2
        try:
            dump = _fetch_sticker_set(token, args.set_name)
        except (urllib.error.URLError, RuntimeError, TimeoutError) as exc:
            print(f"getStickerSet failed: {exc}", file=sys.stderr)
            return 1

    updated = apply_sticker_set_dump(catalog, dump)
    out = args.out or args.catalog
    write_catalog(out, updated)
    mapped = sum(1 for mood in updated.moods() if updated.file_id_for(mood))
    print(f"Wrote {out} — {mapped}/{len(updated.moods())} moods have file_ids")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
