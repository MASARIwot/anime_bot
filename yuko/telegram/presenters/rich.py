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
)

from yuko.domain.view import RichDocument


def _cell(value: str, *, header: bool = False) -> RichBlockTableCell:
    return RichBlockTableCell(text=value or "", align="left", valign="top", is_header=header or None)


def blocks_for(document: RichDocument) -> list:
    blocks: list = []
    if document.title:
        blocks.append(InputRichBlockSectionHeading(text=document.title, size=2))
    if document.intro:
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
        if section.items:
            blocks.append(
                InputRichBlockList(
                    items=[
                        InputRichBlockListItem(blocks=[InputRichBlockParagraph(text=item)])
                        for item in section.items
                    ]
                )
            )
        for label, url in section.links:
            blocks.append(InputRichBlockParagraph(text=f"{label} {url}".strip()))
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
                    InputRichBlockListItem(blocks=[InputRichBlockParagraph(text=source)])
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
    return InputRichMessage(blocks=blocks_for(document), skip_entity_detection=True)
