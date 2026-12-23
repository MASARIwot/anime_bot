"""Structured documents for menu, search, anime, and watch reports."""

from __future__ import annotations

import html

from yuko.agents.research import ResearchReport
from yuko.domain.view import RichDocument, RichSection


def plain(value: object) -> str:
    text = html.unescape(str(value or ""))
    return text.replace("<b>", "").replace("</b>", "").strip()


def menu_document(title: str, intro: str, sections: list[RichSection], footer: str = "") -> RichDocument:
    return RichDocument(kind="menu", title=plain(title), intro=plain(intro), sections=tuple(sections), footer=footer)


def search_document(
    title: str,
    results: list[tuple[str, str, str]],
    intro: str = "",
) -> RichDocument:
    """Build a search screen: one clickable numbered title per hit, optional snippet."""
    cleaned: list[tuple[str, str, str]] = []
    for title_text, url, snippet in results:
        cleaned.append((plain(title_text), str(url or "").strip(), plain(snippet)))
    return RichDocument(
        kind="search",
        title=plain(title),
        intro=plain(intro),
        sections=(RichSection(results=tuple(cleaned)),),
    )


def anime_document(title: str, score: str, synopsis: str, details_summary: str, trailer: str = "") -> RichDocument:
    sources = (trailer,) if trailer else ()
    long = len(synopsis) >= 180
    return RichDocument(
        kind="anime",
        title=plain(title),
        intro=plain(score),
        details_summary=details_summary if long else "",
        details=plain(synopsis) if long else "",
        sections=() if long else (RichSection(items=(plain(synopsis),) if synopsis else ()),),
        sources=sources,
    )


def report_document(report: ResearchReport, *, short: bool = False) -> RichDocument:
    findings = report.findings or ""
    if short and len(findings) > 400:
        findings = findings[:400].rstrip() + "…"
    sources = () if short else tuple(report.sources[:6])
    return RichDocument(
        kind="report",
        title=plain(report.title or ""),
        intro=plain(findings),
        sources=sources,
    )
