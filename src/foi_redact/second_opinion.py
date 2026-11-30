"""Second opinion on one suggested redaction: Agentaus argues both sides.

It is advice only; the officer still decides. Conditional exemptions (s47C, s47E, s47F,
s47G) carry a public interest test under FOI Act s11A(5); s33, s37, s42 and s45 do not.
"""

from __future__ import annotations

import pymupdf
from pydantic import ValidationError

from .agentaus_client import AgentausClient
from .detectors.agentaus import extract_json
from .extract import locate
from .merge import box_is_covered
from .models import EXEMPTION_LABELS, Exemption, Recommendation, SecondOpinion, Suggestion

CONDITIONAL = {Exemption.S47C, Exemption.S47E, Exemption.S47F, Exemption.S47G}

SYSTEM_PROMPT = f"""You are a senior Australian FOI adviser giving a balanced second opinion.
An FOI officer has proposed a redaction under the Freedom of Information Act 1982 (Cth)
and wants you to argue both sides of it. This is advice only; the officer still decides.

Redact as little as possible: only what genuinely needs protection, and prefer the narrowest
wording that still protects it.
Take the other proposed redactions on the page into account: text already proposed for
redaction is protected, so judge what else still needs it.

Reply with JSON only, no prose, in exactly this shape:
{{"recommendation": "...", "summary": "...", "case_for_redacting": "...",
"case_for_releasing": "...", "public_interest": "...", "narrower_text": "..."}}

Rules:
- "recommendation" is one of: {", ".join(r.value for r in Recommendation)}.
- "summary" is one short sentence an FOI officer can check.
- "public_interest" is only for conditional exemptions (s47C, s47E, s47F, s47G), where the
  FOI Act s11A(5) public interest test applies; otherwise it must be "".
- "narrower_text" is only when "recommendation" is "redact_less": copy the narrower wording
  exactly from the proposed text, character for character. Otherwise it must be null.
"""


class SecondOpinionError(RuntimeError):
    """The second opinion reply was not a JSON object or failed validation."""


def build_request(suggestion: Suggestion, page_text: str, suggestions: list[Suggestion]) -> str:
    """The user message: the proposal, the page, and the other proposals on it."""
    conditional = suggestion.exemption in CONDITIONAL
    others = [o for o in suggestions if o.page == suggestion.page and o.id != suggestion.id]
    other_lines = "\n".join(f"- {o.text} ({o.exemption.value}, {o.decision.value})" for o in others)
    return (
        f"Proposed redaction: {suggestion.text}\n"
        f"Category: {suggestion.category.value}\n"
        f"Exemption: {suggestion.exemption.value} - {EXEMPTION_LABELS[suggestion.exemption]}\n"
        f"Conditional exemption (public interest test applies): {'yes' if conditional else 'no'}\n"
        f"Reason: {suggestion.reason}\n"
        f"Other proposed redactions on this page: {other_lines or 'none'}\n\n"
        f"Page text:\n{page_text}"
    )


def _fold(s: str) -> str:
    return " ".join(s.split()).lower()


def parse_opinion(reply: str, suggestion: Suggestion) -> SecondOpinion:
    """Validate the model's reply, tightening narrower_text and public_interest."""
    payload = extract_json(reply)
    if not isinstance(payload, dict):
        raise SecondOpinionError("Second opinion reply was not a JSON object")
    try:
        opinion = SecondOpinion.model_validate(payload)
    except ValidationError as exc:
        raise SecondOpinionError(f"Second opinion failed validation: {exc}") from exc

    folded = _fold(suggestion.text)
    narrower = opinion.narrower_text
    if not narrower or _fold(narrower) == folded or _fold(narrower) not in folded:
        narrower = None
    public_interest = opinion.public_interest if suggestion.exemption in CONDITIONAL else ""
    return opinion.model_copy(
        update={"narrower_text": narrower, "public_interest": public_interest}
    )


def get_second_opinion(
    client: AgentausClient,
    suggestion: Suggestion,
    page_text: str,
    suggestions: list[Suggestion],
) -> SecondOpinion:
    """Ask Agentaus for a second opinion on one suggestion."""
    reply = client.chat(SYSTEM_PROMPT, build_request(suggestion, page_text, suggestions))
    return parse_opinion(reply, suggestion)


def apply_narrower(suggestion: Suggestion, page: pymupdf.Page) -> bool:
    """Shrink the suggestion to the second opinion's narrower text, if it can be applied.

    Only boxes inside the suggestion's original boxes are kept, so a narrower phrase that
    also appears elsewhere on the page is never redacted there.
    """
    opinion = suggestion.second_opinion
    if opinion is None or not opinion.narrower_text:
        return False
    boxes = [
        b
        for b in locate(page, opinion.narrower_text)
        if any(box_is_covered(b, original) for original in suggestion.boxes)
    ]
    if not boxes:
        return False
    original = suggestion.text
    suggestion.text = opinion.narrower_text
    suggestion.boxes = boxes
    suggestion.reason = f"{suggestion.reason} (narrowed from '{original}' after second opinion)"
    return True
