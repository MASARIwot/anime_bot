"""HTML escaping for chat replies."""

from __future__ import annotations

import html


def escape_html(text: str) -> str:
    return html.escape(text or "", quote=False)


def prepared_text(text: str, *, already_html: bool) -> str:
    if already_html:
        return text
    return escape_html(text)


def escape_dynamic(text: str) -> str:
    """Escape a value that will be placed inside trusted HTML."""
    return escape_html(text)
