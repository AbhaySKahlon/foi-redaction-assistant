"""Draft the FOI decision letter (statement of reasons) to the applicant with Agentaus.

Privacy by design: Agentaus only sees the schedule of documents (pages, how many
redactions, which exemptions, the decision). It never sees the redacted text itself. As a
second safety net, `find_leaked_text` checks the draft for any approved redaction text
before the officer can download it.

The draft is a starting point only. The decision maker edits, checks and signs it.
"""

from __future__ import annotations

import re

from .agentaus_client import AgentausClient
from .models import EXEMPTION_LABELS, Decision, Exemption, Suggestion
from .schedule import ScheduleRow

MANUAL_REVIEW = "MANUAL REVIEW REQUIRED"

SYSTEM_PROMPT = """You draft decision letters for an Australian Government agency under the
Freedom of Information Act 1982 (Cth). An FOI officer has finished reviewing a document and
gives you the schedule of documents. Write the decision letter to the FOI applicant.

The letter must:
- Use plain, polite, professional Australian English.
- State the decision for the document: released in full, released in part, or refused.
- For each exemption applied, name the section and explain in general terms why it applies
  (statement of reasons under s26). Never guess or invent what the redacted material says.
- State which pages are released in full and which are released in part.
- Explain review rights: internal review by the agency (apply within 30 days, s54B), and
  Information Commissioner review by the OAIC (apply within 60 days, s54S).
- Use square-bracket placeholders for anything not given, such as [Applicant name],
  [Request reference], [Date], [Decision maker name and position].

Reply with the letter text only: no preamble, no notes, no Markdown code fences.
"""


class DecisionLetterError(RuntimeError):
    """The letter could not be drafted safely."""


def build_request(
    document: str,
    rows: list[ScheduleRow],
    *,
    manually_reviewed: bool = False,
    reference: str = "",
) -> str:
    """The user message: the schedule only, never the redacted text."""
    unresolved = [r.page for r in rows if r.decision.startswith(MANUAL_REVIEW)]
    if unresolved and not manually_reviewed:
        pages = ", ".join(str(p) for p in unresolved)
        raise DecisionLetterError(
            f"Page(s) {pages} still need manual review before a letter can be drafted."
        )

    used = sorted({e for r in rows for e in _codes(r.exemptions)})
    lines = [
        f"Document: {document}",
        f"Request reference: {reference.strip() or '[Request reference]'}",
        f"Total pages: {len(rows)}",
        "",
        "Schedule of documents:",
    ]
    for r in rows:
        decision = (
            "Decided by the officer after manual review"
            if r.decision.startswith(MANUAL_REVIEW)
            else r.decision
        )
        exemptions = f"; exemptions: {r.exemptions}" if r.exemptions else ""
        lines.append(f"- Page {r.page}: {decision}; {r.redactions} redaction(s){exemptions}")
    lines.append("")
    lines.append("Exemptions applied:")
    if used:
        lines += [f"- {e.value}: {EXEMPTION_LABELS[e]}" for e in used]
    else:
        lines.append("- none (the document is released in full)")
    return "\n".join(lines)


def _codes(exemptions: str) -> list[Exemption]:
    """'s47F (Personal privacy); s42 (...)' -> [Exemption.S47F, Exemption.S42]."""
    found = re.findall(r"\bs\d+[A-Z]?\b", exemptions)
    return [Exemption(code) for code in found if code in Exemption._value2member_map_]


def _clean(reply: str) -> str:
    """Strip Markdown code fences if the model added them anyway."""
    text = reply.strip()
    text = re.sub(r"^```[a-zA-Z]*\s*\n", "", text)
    text = re.sub(r"\n```\s*$", "", text)
    return text.strip()


def _fold(s: str) -> str:
    return " ".join(s.split()).lower()


def find_leaked_text(letter: str, suggestions: list[Suggestion]) -> list[str]:
    """Approved redaction text that appears in the letter. Must be empty before release."""
    folded = _fold(letter)
    return sorted(
        {
            s.text
            for s in suggestions
            if s.decision == Decision.APPROVED
            and len(s.text.strip()) >= 3
            and _fold(s.text) in folded
        }
    )


def draft_decision_letter(
    client: AgentausClient,
    document: str,
    rows: list[ScheduleRow],
    suggestions: list[Suggestion],
    *,
    manually_reviewed: bool = False,
    reference: str = "",
) -> str:
    """Ask Agentaus for a draft letter, then refuse it if any redacted text slipped in."""
    if find_leaked_text(document, suggestions):
        document = "[Document title]"  # the file name itself contains redacted text
    request = build_request(
        document, rows, manually_reviewed=manually_reviewed, reference=reference
    )
    letter = _clean(client.chat(SYSTEM_PROMPT, request))
    if not letter:
        raise DecisionLetterError("Agentaus returned an empty letter.")
    leaked = find_leaked_text(letter, suggestions)
    if leaked:
        raise DecisionLetterError(
            "The draft contained redacted text, so it was discarded. Try again."
        )
    return letter
