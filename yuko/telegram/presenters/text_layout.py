"""Fit outgoing text to Telegram's message and caption limits.

Plain text is cut first and escaped per part, so an entity or tag is never
sliced. Trusted HTML (``html=True``) is split by visible length with its tags
kept balanced.
"""

from __future__ import annotations

from yuko.domain.text_limits import (
    CAPTION_LIMIT,
    MESSAGE_LIMIT,
    HtmlSplitter,
    PlainTextSplitter,
)
from yuko.telegram.presenters.escaping import prepared_text


class TelegramTextLayout:
    def __init__(
        self,
        plain: PlainTextSplitter | None = None,
        markup: HtmlSplitter | None = None,
    ) -> None:
        self._plain = plain or PlainTextSplitter()
        self._markup = markup or HtmlSplitter()

    def fit(self, text: str, *, html: bool, limit: int = MESSAGE_LIMIT, autolink: bool = True) -> str:
        """One Telegram-ready part; a cut ends with an ellipsis."""
        if html:
            return self._markup.fit(text, limit)
        return prepared_text(self._plain.fit(text, limit), already_html=False, autolink=autolink)

    def caption(self, text: str, *, html: bool, autolink: bool = True) -> str:
        return self.fit(text, html=html, limit=CAPTION_LIMIT, autolink=autolink)

    def split(
        self,
        text: str,
        *,
        html: bool,
        first_limit: int = MESSAGE_LIMIT,
        autolink: bool = True,
    ) -> list[str]:
        """Telegram-ready parts: the first fits ``first_limit``, the rest one message each."""
        if html:
            return self._markup.split(text, MESSAGE_LIMIT, first_limit=first_limit)
        return [
            prepared_text(part, already_html=False, autolink=autolink)
            for part in self._plain.split(text, MESSAGE_LIMIT, first_limit=first_limit)
        ]


TEXT_LAYOUT = TelegramTextLayout()
