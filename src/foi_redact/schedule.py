"""Draft schedule of documents: what was redacted, where, and under which provision."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from .models import EXEMPTION_LABELS, Decision, Suggestion


@dataclass(frozen=True)
class ScheduleRow:
    document: str
    page: int  # 1-based, as people read it
    redactions: int
    exemptions: str
    decision: str


def build_schedule(
    document: str,
    page_count: int,
    suggestions: list[Suggestion],
    unchecked_pages: dict[int, str] | None = None,
) -> list[ScheduleRow]:
    """One row per page. Pages the tool couldn't fully check are never marked for release."""
    unchecked = unchecked_pages or {}
    approved = [s for s in suggestions if s.decision == Decision.APPROVED]
    rows = []
    for page in range(page_count):
        on_page = [s for s in approved if s.page == page]
        codes = sorted({s.exemption for s in on_page})
        rows.append(
            ScheduleRow(
                document=document,
                page=page + 1,
                redactions=sum(len(s.boxes) for s in on_page),
                exemptions="; ".join(f"{c.value} ({EXEMPTION_LABELS[c]})" for c in codes),
                decision=(
                    f"MANUAL REVIEW REQUIRED ({unchecked[page]})"
                    if page in unchecked
                    else "Release in part"
                    if on_page
                    else "Release in full"
                ),
            )
        )
    return rows


def schedule_to_csv(rows: list[ScheduleRow]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Document", "Page", "Redactions", "Exemptions applied", "Decision"])
    for r in rows:
        writer.writerow([r.document, r.page, r.redactions, r.exemptions, r.decision])
    return buf.getvalue()
