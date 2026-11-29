"""Full pipeline on the sample briefing note, with a fake Agentaus that replies realistically.

Covers: rules + Agentaus together, a hallucinated item being dropped, a short name kept
where it appears on its own, review decisions, and a leak-free release package.
"""

import json
from pathlib import Path

import httpx
import pymupdf
import pytest

from foi_redact.agentaus_client import AgentausClient
from foi_redact.config import Settings
from foi_redact.models import Decision, Exemption, Source
from foi_redact.pipeline import scan_pdf
from foi_redact.release import build_release_package
from foi_redact.review import set_decisions

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "briefing_note.pdf"

FAKE_REPLIES = {
    "Page 1": [
        ("Priya Ramanathan", "personal_identifier", "s47F", 0.9),
        ("was on stress leave in February", "health", "s47F", 0.85),
        ("Ms Ramanathan's bank details", "financial", "s47F", 0.9),  # not on the page
    ],
    "Page 2": [
        ("Legal advice from the Australian Government Solicitor", "legal_advice", "s42", 0.8),
        ("$182.40 per assessment", "commercial", "s47G", 0.7),
        ("the original decision was probably wrong", "deliberative", "s47C", 0.6),
    ],
}


def fake_agentaus(request: httpx.Request) -> httpx.Response:
    user = json.loads(request.content)["messages"][1]["content"]
    page = user.split(" text:")[0]
    findings = [
        {"text": t, "category": c, "exemption": e, "reason": "fake", "confidence": p}
        for t, c, e, p in FAKE_REPLIES.get(page, [])
    ]
    content = "```json\n" + json.dumps({"findings": findings}) + "\n```"
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


@pytest.fixture
def client():
    with AgentausClient(
        Settings(api_key="test"), transport=httpx.MockTransport(fake_agentaus)
    ) as c:
        yield c


def test_full_run(client):
    if not SAMPLE.exists():
        pytest.skip("run scripts/make_samples.py first")
    pdf = SAMPLE.read_bytes()

    result = scan_pdf(pdf, client)
    by_text = {s.text: s for s in result.suggestions}

    assert result.warnings == []
    assert "Ms Ramanathan's bank details" not in by_text  # hallucination dropped
    assert {Source.RULE, Source.AGENTAUS} <= {s.source for s in result.suggestions}
    assert (
        by_text["Legal advice from the Australian Government Solicitor"].exemption == Exemption.S42
    )
    # Like the real Agentaus, the fake one only names "Priya Ramanathan" in full.
    # The name safety net must still catch "Ms Ramanathan lodged a complaint…".
    assert by_text["Ramanathan"].source == Source.NAME_FOLLOW_UP

    # Officer: approve everything except the low-confidence ABN and deliberative line.
    set_decisions(result.suggestions, Decision.REJECTED, page=1, min_confidence=0.0)
    for s in result.suggestions:
        if s.decision == Decision.PENDING:
            s.decision = Decision.APPROVED
    by_text["Legal advice from the Australian Government Solicitor"].decision = Decision.APPROVED

    package = build_release_package("briefing_note.pdf", pdf, result.page_count, result.suggestions)
    assert package.safe_to_release

    with pymupdf.open(stream=package.redacted_pdf, filetype="pdf") as doc:
        page1, page2 = (" ".join(p.get_text().split()) for p in doc)
    for gone in ["Ramanathan", "stress leave", "0412 345 678", "123 456 782", "2123 45670 1"]:
        assert gone not in page1
    assert "Northgate" in page1 and "Daniel Okafor" in page1  # official stays
    assert "Australian Government Solicitor" not in page2
    assert "$182.40" in page2  # rejected, so released
    assert "s42 (Legal professional privilege)" in package.schedule_csv
