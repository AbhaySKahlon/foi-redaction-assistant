"""Build the release package and check it before anything leaves the officer's hands.

The package is:
- the redacted PDF (for release),
- the schedule of documents (for release with the decision),
- the decision log (INTERNAL: it contains the redacted text, so it is never released).

`find_leaks` re-reads the redacted PDF and confirms every approved redaction is really gone.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import UTC, datetime

from .extract import open_pdf
from .models import Decision, Suggestion
from .redact import apply_redactions
from .schedule import build_schedule, schedule_to_csv


@dataclass(frozen=True)
class ReleasePackage:
    redacted_pdf: bytes
    schedule_csv: str
    decision_log_csv: str
    leaks: list[Suggestion]
    unchecked_pages: dict[int, str]

    @property
    def safe_to_release(self) -> bool:
        """No approved text can be extracted. Unchecked pages are handled separately:
        they need the officer's manual review, which only a person can confirm."""
        return not self.leaks


def _flat(s: str) -> str:
    return " ".join(s.split()).lower()


def find_leaks(redacted_pdf: bytes, suggestions: list[Suggestion]) -> list[Suggestion]:
    """Approved suggestions whose text can still be extracted from the redacted PDF."""
    with open_pdf(redacted_pdf) as doc:
        pages = [_flat(page.get_text("text")) for page in doc]
    return [
        s for s in suggestions if s.decision == Decision.APPROVED and _flat(s.text) in pages[s.page]
    ]


def decision_log_to_csv(document: str, suggestions: list[Suggestion], exported_at: str) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Document",
            "Page",
            "Decision",
            "Source",
            "Category",
            "Exemption",
            "Confidence",
            "Reason",
            "Text",
            "Second opinion",
            "Exported at (UTC)",
        ]
    )
    for s in sorted(suggestions, key=lambda s: (s.page, s.decision.value)):
        opinion = (
            f"{s.second_opinion.recommendation.value}: {s.second_opinion.summary}"
            if s.second_opinion
            else ""
        )
        writer.writerow(
            [
                document,
                s.page + 1,
                s.decision.value,
                s.source.value,
                s.category.value,
                s.exemption.value,
                f"{s.confidence:.2f}",
                s.reason,
                s.text,
                opinion,
                exported_at,
            ]
        )
    return buf.getvalue()


def build_release_package(
    document: str,
    pdf: bytes,
    page_count: int,
    suggestions: list[Suggestion],
    *,
    label: bool = True,
    unchecked_pages: dict[int, str] | None = None,
) -> ReleasePackage:
    if any(s.decision == Decision.PENDING for s in suggestions):
        raise ValueError("Every suggestion needs a decision before export.")

    redacted = apply_redactions(pdf, suggestions, label=label)
    exported_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
    return ReleasePackage(
        redacted_pdf=redacted,
        schedule_csv=schedule_to_csv(
            build_schedule(document, page_count, suggestions, unchecked_pages)
        ),
        decision_log_csv=decision_log_to_csv(document, suggestions, exported_at),
        leaks=find_leaks(redacted, suggestions),
        unchecked_pages=dict(unchecked_pages or {}),
    )
