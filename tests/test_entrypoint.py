"""The image ships one bot: the Yuko rewrite. Fail if the pre-rewrite bot returns."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

REMOVED_BOT_PATHS = ("main.py", "config.py", "persona.py", "agent", "handlers", "services")


def _dockerfile() -> str:
    return (ROOT / "Dockerfile").read_text(encoding="utf-8")


def test_pre_rewrite_bot_paths_are_absent() -> None:
    returned = [name for name in REMOVED_BOT_PATHS if (ROOT / name).exists()]
    assert not returned, f"pre-rewrite bot paths are back at the repo root: {returned}"


def test_image_cmd_runs_yuko() -> None:
    match = re.search(r"^CMD\s+(\[.*\])\s*$", _dockerfile(), re.MULTILINE)
    assert match, "Dockerfile has no exec-form CMD"
    assert json.loads(match.group(1)) == ["python", "-m", "yuko.main"]


def test_image_copies_no_pre_rewrite_sources() -> None:
    copied = " ".join(
        line.split(None, 1)[1] for line in _dockerfile().splitlines() if line.startswith("COPY ")
    ).split()
    leaked = sorted({token.rstrip("/") for token in copied} & set(REMOVED_BOT_PATHS))
    assert not leaked, f"Dockerfile copies pre-rewrite sources: {leaked}"
