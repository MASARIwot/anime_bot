"""Quiet café gestures: one free reaction, or a short join hello."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

QuietKind = Literal["hello", "thanks"]

# Telegram bots may set only ReactionTypeEmoji values. 👋 is not on that list.
# Paid reactions (⭐) are forbidden for bots.
HELLO_REACTION = "🤗"
THANKS_REACTION = "🙏"
PAID_REACTION = "⭐"
ALLOWED_QUIET_REACTIONS: frozenset[str] = frozenset({HELLO_REACTION, THANKS_REACTION})


@dataclass(frozen=True, slots=True)
class QuietReaction:
    """One free emoji reaction for a hello or a thanks."""

    kind: QuietKind
    emoji: str

    def __post_init__(self) -> None:
        if self.emoji == PAID_REACTION or self.emoji not in ALLOWED_QUIET_REACTIONS:
            raise ValueError(f"quiet reaction must be a free allowed emoji, got {self.emoji!r}")
        expected = HELLO_REACTION if self.kind == "hello" else THANKS_REACTION
        if self.emoji != expected:
            raise ValueError(f"{self.kind} uses {expected}, not {self.emoji}")


@dataclass(frozen=True, slots=True)
class JoinedPerson:
    """A member from a Telegram join update, without aiogram types."""

    user_id: int
    first_name: str
    is_bot: bool
    username: str | None = None


@dataclass(frozen=True, slots=True)
class JoinNote:
    """Humans who joined, and whether the burst detector already alarmed."""

    humans: tuple[JoinedPerson, ...]
    burst: bool
    burst_count: int
