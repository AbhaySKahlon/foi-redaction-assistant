"""Contextual detection with Agentaus: the judgement calls rules can't make.

The model returns JSON. We never trust it blindly:
- items that don't match our schema are dropped;
- items whose text isn't actually on the page are dropped (no hallucinated redactions).
"""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, ValidationError

from ..agentaus_client import AgentausClient
from ..models import Category, Exemption, Finding, Source

SYSTEM_PROMPT = f"""You are an assistant to an Australian Government FOI officer.
You review one page of a document that may be released under the
Freedom of Information Act 1982 (Cth).

Find text that may need redacting: personal information about individuals (names of private
citizens, addresses, health, family, employment details), confidential business information,
legal advice, and deliberative material such as draft opinions or recommendations.
Do NOT flag the names or work titles of public servants acting in their official role.

Reply with JSON only, no prose, in exactly this shape:
{{"findings": [{{"text": "...", "category": "...", "exemption": "...", "reason": "...",
"confidence": 0.0}}]}}

Rules:
- "text" must be copied exactly from the page, character for character, and be as short as
  possible while covering the sensitive part.
- List EVERY mention of a private individual as its own finding, including short forms
  such as "Ms Smith", a surname alone, a first name alone, or a possessive like "Smith's".
  A later "Ms Smith" identifies the person just as much as the full name does.
- "category" is one of: {", ".join(c.value for c in Category)}.
- "exemption" is one of: {", ".join(e.value for e in Exemption)}.
- "reason" is one short sentence an FOI officer can check.
- "confidence" is between 0 and 1.
- If nothing needs redacting, reply {{"findings": []}}.
"""


class _LlmItem(BaseModel):
    text: str
    category: Category
    exemption: Exemption
    reason: str
    confidence: float


def parse_findings(reply: str, page: int, page_text: str) -> list[Finding]:
    """Turn the model's reply into validated findings that really occur on the page."""
    payload = _extract_json(reply)
    if payload is None:
        return []
    items = payload.get("findings", []) if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return []

    normalised_page = _normalise(page_text)
    findings: list[Finding] = []
    for raw in items:
        try:
            item = _LlmItem.model_validate(raw)
        except ValidationError:
            continue
        text = item.text.strip()
        if not text or _normalise(text) not in normalised_page:
            continue  # not on the page: never redact something we can't point to
        findings.append(
            Finding(
                page=page,
                text=text,
                category=item.category,
                exemption=item.exemption,
                reason=item.reason.strip(),
                confidence=min(max(item.confidence, 0.0), 1.0),
                source=Source.AGENTAUS,
            )
        )
    return findings


def detect_with_agentaus(client: AgentausClient, page: int, text: str) -> list[Finding]:
    if not text.strip():
        return []
    reply = client.chat(SYSTEM_PROMPT, f"Page {page + 1} text:\n\n{text}")
    return parse_findings(reply, page, text)


def _extract_json(reply: str) -> object | None:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", reply.strip(), flags=re.IGNORECASE)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}|\[.*\]", cleaned, flags=re.DOTALL)  # JSON wrapped in prose
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


def _normalise(s: str) -> str:
    return " ".join(s.split()).lower()
