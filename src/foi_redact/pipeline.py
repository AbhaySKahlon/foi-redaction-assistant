"""Scan a PDF: extract text, run detectors, merge, and locate each finding on the page."""

from __future__ import annotations

from dataclasses import dataclass, field

from .agentaus_client import AgentausClient, AgentausError
from .detectors import detect_with_agentaus, detect_with_rules
from .extract import locate, open_pdf, page_texts
from .merge import drop_covered, merge_findings
from .models import Finding, Suggestion
from .names import follow_up_mentions


@dataclass
class ScanResult:
    suggestions: list[Suggestion]
    warnings: list[str] = field(default_factory=list)
    page_count: int = 0
    # Pages the tool could not fully check (0-based index -> why). Never auto-release these.
    unchecked_pages: dict[int, str] = field(default_factory=dict)


def scan_pdf(data: bytes, client: AgentausClient | None = None) -> ScanResult:
    """Scan every page. Without a client, only the rule detector runs."""
    warnings: list[str] = []
    findings: list[Finding] = []
    unchecked: dict[int, str] = {}

    with open_pdf(data) as doc:
        pages = page_texts(doc)
        for page in pages:
            if not page.text.strip():
                unchecked[page.index] = "no text layer (scanned?)"
                warnings.append(
                    f"Page {page.index + 1} has no text layer (scanned?). It was not checked."
                )
                continue
            findings.extend(detect_with_rules(page.index, page.text))
            if client is not None:
                try:
                    findings.extend(detect_with_agentaus(client, page.index, page.text))
                except AgentausError as exc:
                    unchecked[page.index] = "Agentaus check failed; rules only"
                    warnings.append(f"Agentaus failed on page {page.index + 1}: {exc}")

        suggestions: list[Suggestion] = []
        for f in merge_findings(findings):
            boxes = locate(doc[f.page], f.text)
            if not boxes:
                warnings.append(
                    f"Could not locate '{f.text[:40]}' on page {f.page + 1}; review it manually."
                )
                continue
            suggestions.append(Suggestion(**f.model_dump(), boxes=boxes))

        suggestions = drop_covered(suggestions)
        # Safety net: other mentions (e.g. "Ms Ramanathan") of names flagged above.
        suggestions += follow_up_mentions(doc, suggestions)

    return ScanResult(
        suggestions=suggestions,
        warnings=warnings,
        page_count=len(pages),
        unchecked_pages=unchecked,
    )
