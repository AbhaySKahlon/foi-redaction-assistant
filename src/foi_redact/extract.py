"""PDF reading helpers. Runs locally; no document content leaves the machine here."""

from __future__ import annotations

from dataclasses import dataclass

import pymupdf

from .models import Box


@dataclass(frozen=True)
class PageText:
    index: int  # 0-based
    text: str


def open_pdf(data: bytes) -> pymupdf.Document:
    return pymupdf.open(stream=data, filetype="pdf")


def page_texts(doc: pymupdf.Document) -> list[PageText]:
    return [PageText(index=i, text=page.get_text("text")) for i, page in enumerate(doc)]


def locate(page: pymupdf.Page, text: str) -> list[Box]:
    """Every place `text` appears on `page`, as boxes. Empty if it can't be found."""
    rects = page.search_for(text.strip())
    return [Box(x0=r.x0, y0=r.y0, x1=r.x1, y1=r.y1) for r in rects]
