"""Soft café public-nudge copy: variety, light context, PG-13 voice.

Used by the MOD-01 auto-nudge path. Keeps one short line per hit; cooldown in
``NudgeCooldown`` still throttles spam. No LLM — cue matching is lexical only.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Iterable

# Moods allowed on public café auto-nudges (must exist in stickers.json).
CAFE_NUDGE_MOODS: tuple[str, ...] = ("warn-light", "shy", "clown")
DEFAULT_NUDGE_MOOD = "warn-light"

# Cue buckets → preferred template tags (first match wins among scored tags).
_COFFEE_CUES = re.compile(
    r"\b("
    r"кав\w*|кофе|латте|latte|еспресо|espresso|капуч\w*|cappuccin\w*|"
    r"меню|menu|чай|tea|бариста|barista|цукор|sugar|піна|foam|"
    r"drink|напій|напо[їй]"
    r")\b",
    re.IGNORECASE | re.UNICODE,
)
_ANIME_CUES = re.compile(
    r"\b("
    r"аніме|anime|сері[яї]|episode|сезон|season|манґа|manga|"
    r"опенінг|opening|ендінг|ending|персонаж|character|вайфу|waifu|"
    r"шонен|shonen|сьодзьо|shoujo"
    r")\b",
    re.IGNORECASE | re.UNICODE,
)
_CLOWN_CUES = re.compile(
    r"\b("
    r"сука|сучк\w*|нахуй|пішов\w*|пішла\w*|хуйло|пизд\w*|йобан\w*|"
    r"мудак|мудачк\w*|fuck|bitch|asshole|cunt|motherfuck\w*"
    r")\b",
    re.IGNORECASE | re.UNICODE,
)

# tag → (ua template, en template). Always include {name}.
_TEMPLATES: dict[str, tuple[str, str]] = {
    "classic": (
        "гей {name}, легше~ ми каву варимо, не отруту ☕",
        "easy, {name} — we brew lattes here, not venom ☕",
    ),
    "foam": (
        "гей {name}, пиши м'якше — піна на лате вже тремтить ☕",
        "hey {name}, soften it — the latte foam is already shaking ☕",
    ),
    "menu": (
        "гей {name}, у меню немає «токсик шот», є лише кава~",
        "hey {name}, the menu has coffee, not a toxicity shot~",
    ),
    "sugar": (
        "гей {name}, менше перцю, більше цукру в чаті, добре? ☕",
        "hey {name}, less spice, more sugar in the chat, yeah? ☕",
    ),
    "barista": (
        "гей {name}, бариста просить: без отрути в залі, тільки аромат ☕",
        "hey {name}, barista says: aroma only — no poison on the floor ☕",
    ),
    "anime": (
        "гей {name}, це кав'ярня, не фінал сезону з драмою — легше~",
        "hey {name}, this is a café, not a season finale meltdown — easy~",
    ),
    "shy": (
        "гей {name}… ну ти ж не серйозно? кав'ярня, не арена ☕",
        "hey {name}… you serious? café vibes, not an arena ☕",
    ),
    "clown": (
        "гей {name}, клоун-час закінчився — повертаймось до чаю 🤡",
        "hey {name}, clown hour's over — back to tea 🤡",
    ),
}

# Which sticker mood pairs with each tag (all must be in CAFE_NUDGE_MOODS).
_TAG_MOOD: dict[str, str] = {
    "classic": "warn-light",
    "foam": "warn-light",
    "menu": "warn-light",
    "sugar": "warn-light",
    "barista": "warn-light",
    "anime": "shy",
    "shy": "shy",
    "clown": "clown",
}

_DEFAULT_TAGS: tuple[str, ...] = ("classic", "foam", "menu", "sugar", "barista", "shy")


@dataclass(frozen=True, slots=True)
class CafeNudge:
    """One public café nudge line + optional sticker mood."""

    text: str
    mood: str
    tag: str


def _safe_name(language: str, name: str) -> str:
    stripped = name.strip()
    if stripped:
        return stripped
    return "you" if language == "en" else "ти"


def _haystack(trigger_text: str, recent_context: str) -> str:
    # Prefer the triggering line; fold a little recent chat for light cues.
    parts = [trigger_text or "", recent_context or ""]
    return "\n".join(p.strip() for p in parts if p and p.strip())


def _preferred_tags(haystack: str) -> list[str]:
    """Order tags by light context cues (still PG-13 café voice)."""
    preferred: list[str] = []
    if haystack and _CLOWN_CUES.search(haystack):
        preferred.extend(["clown", "classic", "shy"])
    if haystack and _COFFEE_CUES.search(haystack):
        preferred.extend(["barista", "foam", "menu", "sugar", "classic"])
    if haystack and _ANIME_CUES.search(haystack):
        preferred.extend(["anime", "shy", "classic"])
    # Always allow the default pool so variety never collapses.
    for tag in _DEFAULT_TAGS:
        if tag not in preferred:
            preferred.append(tag)
    # clown stays available even without hard cues (rare spice).
    if "clown" not in preferred:
        preferred.append("clown")
    if "anime" not in preferred:
        preferred.append("anime")
    return preferred


def _stable_index(seed: str, size: int) -> int:
    if size <= 0:
        return 0
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % size


def pick_cafe_nudge(
    language: str,
    name: str,
    *,
    trigger_text: str = "",
    recent_context: str = "",
    seed: str | None = None,
) -> CafeNudge:
    """Pick a short café nudge; vary copy + mood from light context.

    ``seed`` makes the choice stable for tests (default: name+trigger+context).
    """
    safe = _safe_name(language, name)
    hay = _haystack(trigger_text, recent_context)
    tags = _preferred_tags(hay)
    # Bias toward the top cue bucket, but rotate within the first few so copy
    # stays varied without always landing on the same line.
    has_context_cue = bool(
        hay
        and (
            _CLOWN_CUES.search(hay)
            or _COFFEE_CUES.search(hay)
            or _ANIME_CUES.search(hay)
        )
    )
    window_size = 5 if has_context_cue else 4
    window = tags[: max(3, min(window_size, len(tags)))]
    choice_seed = seed if seed is not None else f"{safe}|{trigger_text}|{hay[:160]}"
    tag = window[_stable_index(choice_seed, len(window))]
    ua, en = _TEMPLATES[tag]
    template = en if language == "en" else ua
    mood = _TAG_MOOD.get(tag, DEFAULT_NUDGE_MOOD)
    if mood not in CAFE_NUDGE_MOODS:
        mood = DEFAULT_NUDGE_MOOD
    return CafeNudge(text=template.format(name=safe), mood=mood, tag=tag)


def nudge_templates(language: str) -> tuple[str, ...]:
    """All formatted skeletons for tests / i18n sanity (name placeholder kept)."""
    out: list[str] = []
    for ua, en in _TEMPLATES.values():
        out.append(en if language == "en" else ua)
    return tuple(out)


def cafe_nudge_tags() -> tuple[str, ...]:
    return tuple(_TEMPLATES.keys())


def iter_nudge_moods() -> Iterable[str]:
    return CAFE_NUDGE_MOODS
