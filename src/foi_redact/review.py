"""Helpers for the officer's review: bulk decisions, context, progress, manual redactions.

Kept out of the Streamlit file so they can be tested and reused by any future interface.
"""

from __future__ import annotations

from dataclasses import dataclass

import pymupdf

from .models import Box, Category, Decision, Exemption, Source, Suggestion


@dataclass(frozen=True)
class Line:
    """One line of text on a page, with the box that covers it."""

    text: str
    box: Box


def page_lines(doc: pymupdf.Document, index: int) -> list[Line]:
    """Lines of text on a page, top to bottom, for whole-line manual redaction."""
    grouped: dict[tuple[int, int], list[tuple]] = {}
    for word in doc[index].get_text("words", sort=True):
        x0, y0, x1, y1, text, block, line, _ = word
        grouped.setdefault((block, line), []).append((x0, y0, x1, y1, text))

    lines = []
    for words in grouped.values():
        box = Box(
            x0=min(w[0] for w in words),
            y0=min(w[1] for w in words),
            x1=max(w[2] for w in words),
            y1=max(w[3] for w in words),
        )
        lines.append(Line(text=" ".join(w[4] for w in words), box=box))
    return sorted(lines, key=lambda line: (round(line.box.y0), line.box.x0))


def context(page_text: str, text: str, width: int = 60) -> str:
    """The found text with some surrounding words, so the officer can judge it in place."""
    flat = " ".join(page_text.split())
    target = " ".join(text.split())
    at = flat.lower().find(target.lower())
    if at < 0:
        return target
    start, end = max(0, at - width), min(len(flat), at + len(target) + width)
    before = ("…" if start > 0 else "") + flat[start:at]
    after = flat[at + len(target) : end] + ("…" if end < len(flat) else "")
    return f"{before}**{flat[at : at + len(target)]}**{after}"


def set_decisions(
    suggestions: list[Suggestion],
    decision: Decision,
    *,
    page: int | None = None,
    source: Source | None = None,
    min_confidence: float | None = None,
    only_pending: bool = True,
) -> list[Suggestion]:
    """Apply one decision to every suggestion matching the filters. Returns those changed."""
    changed = []
    for s in suggestions:
        if only_pending and s.decision != Decision.PENDING:
            continue
        if page is not None and s.page != page:
            continue
        if source is not None and s.source != source:
            continue
        if min_confidence is not None and s.confidence < min_confidence:
            continue
        if s.decision != decision:
            s.decision = decision
            changed.append(s)
    return changed


def pending_by_page(suggestions: list[Suggestion], page_count: int) -> list[int]:
    """Number of undecided suggestions on each page (index = 0-based page)."""
    counts = [0] * page_count
    for s in suggestions:
        if s.decision == Decision.PENDING:
            counts[s.page] += 1
    return counts


def current_step(
    has_document: bool,
    scanned: bool,
    pending: int,
    package_ready: bool,
    letter_ready: bool,
) -> int:
    """Which of the five workflow steps the officer is on (1 = upload … 5 = decision letter)."""
    if not has_document:
        return 1
    if not scanned:
        return 2
    if pending > 0:
        return 3
    if package_ready or letter_ready:
        return 5
    return 4


def manual_suggestion(
    page: int, text: str, boxes: list[Box], exemption: Exemption, reason: str
) -> Suggestion:
    """A redaction the officer added themselves. Approved, since they chose it."""
    return Suggestion(
        page=page,
        text=text.strip(),
        category=Category.OTHER,
        exemption=exemption,
        reason=reason.strip() or "Added by officer",
        confidence=1.0,
        source=Source.MANUAL,
        boxes=boxes,
        decision=Decision.APPROVED,
    )
