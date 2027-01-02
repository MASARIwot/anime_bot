"""Build Telegram rich messages from structured screens."""

from __future__ import annotations

from aiogram.types import (
    InputRichBlockDetails,
    InputRichBlockExpandableBlockQuotation,
    InputRichBlockFooter,
    InputRichBlockList,
    InputRichBlockListItem,
    InputRichBlockParagraph,
    InputRichBlockSectionHeading,
    InputRichBlockTable,
    InputRichMessage,
    RichBlockTableCell,
    RichTextUrl,
)

from yuko.domain.view import RichDocument


def _cell(value: str, *, header: bool = False) -> RichBlockTableCell:
    return RichBlockTableCell(text=value or "", align="left", valign="top", is_header=header or None)


def _http_url(value: str) -> str | None:
    text = (value or "").strip()
    if text.startswith("http://") or text.startswith("https://"):
        return text
    for part in text.split():
        cleaned = part.rstrip(".,);]")
        if cleaned.startswith("http://") or cleaned.startswith("https://"):
            return cleaned
    return None


def _link_paragraph(label: str, url: str) -> InputRichBlockParagraph:
    """Explicit URL entity — skip_entity_detection would leave bare URLs dead."""
    display = (label or url).strip() or url
    return InputRichBlockParagraph(text=RichTextUrl(text=display, url=url))


def _source_paragraph(source: str) -> InputRichBlockParagraph:
    url = _http_url(source)
    if not url:
        return InputRichBlockParagraph(text=source)
    display = source.strip() or url
    return InputRichBlockParagraph(text=RichTextUrl(text=display, url=url))


def blocks_for(document: RichDocument) -> list:
    blocks: list = []
    # /search puts Yuko's grounded line above the result title.
    if document.kind == "search" and document.intro:
        blocks.append(InputRichBlockParagraph(text=document.intro))
    if document.title:
        blocks.append(InputRichBlockSectionHeading(text=document.title, size=2))
    if document.intro and document.kind != "search":
        blocks.append(InputRichBlockParagraph(text=document.intro))
    for section in document.sections:
        if section.heading:
            blocks.append(InputRichBlockSectionHeading(text=section.heading, size=3))
        if section.columns or section.rows:
            cells = []
            if section.columns:
                cells.append([_cell(column, header=True) for column in section.columns])
            for row in section.rows:
                cells.append([_cell(value) for value in row])
            if cells:
                blocks.append(InputRichBlockTable(cells=cells, is_bordered=True, is_striped=True))
        if section.results:
            for index, (title, url, snippet) in enumerate(section.results, start=1):
                label = f"{index}. {title}".strip() if title else f"{index}."
                if url:
                    blocks.append(_link_paragraph(label, url))
                else:
                    blocks.append(InputRichBlockParagraph(text=label))
                if snippet:
                    blocks.append(InputRichBlockParagraph(text=snippet))
        if section.items:
            blocks.append(
                InputRichBlockList(
                    items=[
                        InputRichBlockListItem(blocks=[InputRichBlockParagraph(text=item)])
                        for item in section.items
                    ]
                )
            )
        for index, release in enumerate(section.releases):
            title, url, meta, watch_label, watch_url, video_label, video_url = release
            if index:
                blocks.append(InputRichBlockParagraph(text=" "))
            if url:
                blocks.append(_link_paragraph(title, url))
            elif title:
                blocks.append(InputRichBlockParagraph(text=title))
            parts: list = []
            if meta:
                parts.append(meta)
            if watch_url and watch_label:
                if parts:
                    parts.append(" · ")
                parts.append(RichTextUrl(text=watch_label, url=watch_url))
            if video_url and video_label:
                if parts:
                    parts.append(" · ")
                parts.append(RichTextUrl(text=video_label, url=video_url))
            if parts:
                blocks.append(InputRichBlockParagraph(text=parts if len(parts) > 1 else parts[0]))
        for label, url in section.links:
            if url:
                blocks.append(_link_paragraph(label, url))
    if document.details:
        if document.details_summary:
            blocks.append(
                InputRichBlockDetails(
                    summary=document.details_summary,
                    blocks=[InputRichBlockParagraph(text=document.details)],
                )
            )
        else:
            blocks.append(
                InputRichBlockExpandableBlockQuotation(
                    blocks=[InputRichBlockParagraph(text=document.details)],
                    text=document.details,
                )
            )
    if document.sources:
        blocks.append(
            InputRichBlockList(
                items=[
                    InputRichBlockListItem(blocks=[_source_paragraph(source)])
                    for source in document.sources
                ]
            )
        )
    if document.footer:
        blocks.append(InputRichBlockFooter(text=document.footer))
    if not blocks:
        blocks.append(InputRichBlockParagraph(text=document.title or " "))
    return blocks


def rich_message_for(document: RichDocument) -> InputRichMessage:
    # Keep skip_entity_detection so menu/copy does not pick up accidental @/#.
    # Search/report URLs are explicit RichTextUrl entities instead.
    return InputRichMessage(blocks=blocks_for(document), skip_entity_detection=True)
