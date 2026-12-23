"""The bot message a person replied to, as Yuko stored it. Pure, no I/O."""

from __future__ import annotations

from dataclasses import dataclass

from yuko.domain.memory import BotMessage


@dataclass(frozen=True, slots=True)
class RepliedBotMessage:
    """What a reply to one of Yuko's own messages is about.

    ``whole`` means ``snippet`` is that entire message: a dealt tarot spread with
    every card, side, the question and the answer. The photo and caption on the
    current page show one card of it, so the stored text, not the picture, is
    what the reply asks about.
    """

    snippet: str
    whole: bool = False

    @classmethod
    def from_stored(cls, stored: BotMessage) -> RepliedBotMessage:
        return cls(snippet=stored.snippet, whole=stored.full_text)

    @property
    def reads_replied_media(self) -> bool:
        """Whether the turn should read the photo or video this reply points at."""
        return not self.whole

    def cue(self) -> str:
        if not self.snippet:
            return "[User replied to your message]"
        if self.whole:
            return (
                "[User replied to your message. This is that whole message; the reply is about "
                f"all of it, not only the photo or page on screen: '{self.snippet}']"
            )
        return f"[User replied to your message: '{self.snippet}']"
