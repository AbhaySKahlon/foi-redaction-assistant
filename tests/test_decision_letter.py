import json

import httpx
import pytest

from foi_redact.agentaus_client import AgentausClient, AgentausError
from foi_redact.config import Settings
from foi_redact.decision_letter import (
    DecisionLetterError,
    build_request,
    draft_decision_letter,
    find_leaked_text,
)
from foi_redact.models import Category, Decision, Exemption, Source, Suggestion
from foi_redact.schedule import build_schedule

LETTER = (
    "Dear [Applicant name],\n\nI have decided to release the document in part. "
    "Material has been exempted under s47F (personal privacy).\n\n"
    "You may apply for internal review within 30 days."
)


def _reply(content: str) -> dict:
    return {"choices": [{"index": 0, "message": {"role": "assistant", "content": content}}]}


def _client(handler) -> AgentausClient:
    return AgentausClient(
        Settings(api_key="test-key"),
        transport=httpx.MockTransport(handler),
        backoff_seconds=0,
        max_retries=0,
    )


def _suggestion(text: str, page: int = 0, decision=Decision.APPROVED) -> Suggestion:
    return Suggestion(
        page=page,
        text=text,
        category=Category.PERSONAL_IDENTIFIER,
        exemption=Exemption.S47F,
        reason="Name of a private individual",
        confidence=0.9,
        source=Source.AGENTAUS,
        decision=decision,
    )


SUGGESTIONS = [
    _suggestion("Ms Jane Citizen"),
    _suggestion("0412 345 678"),
    _suggestion("Department of Finance", decision=Decision.REJECTED),
]
ROWS = build_schedule("briefing_note.pdf", 2, SUGGESTIONS)


# ---- request ----


def test_request_has_the_schedule_but_never_the_redacted_text():
    request = build_request("briefing_note.pdf", ROWS, reference="FOI 26/123")
    assert "Page 1: Release in part" in request
    assert "Page 2: Release in full" in request
    assert "s47F: Personal privacy" in request
    assert "FOI 26/123" in request
    assert "Ms Jane Citizen" not in request
    assert "0412 345 678" not in request


def test_request_refuses_pages_still_needing_manual_review():
    rows = build_schedule("scan.pdf", 1, [], unchecked_pages={0: "no extractable text"})
    with pytest.raises(DecisionLetterError, match="manual review"):
        build_request("scan.pdf", rows)
    request = build_request("scan.pdf", rows, manually_reviewed=True)
    assert "after manual review" in request
    assert "MANUAL REVIEW REQUIRED" not in request


def test_request_for_a_document_released_in_full():
    rows = build_schedule("clean.pdf", 1, [])
    assert "none (the document is released in full)" in build_request("clean.pdf", rows)


# ---- drafting ----


def test_draft_sends_schedule_and_returns_letter():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_reply(LETTER))

    with _client(handler) as client:
        letter = draft_decision_letter(client, "briefing_note.pdf", ROWS, SUGGESTIONS)

    assert letter == LETTER
    body = seen["body"]
    assert body["system_prompt_overwrite"] is True
    sent = json.dumps(body["messages"])
    assert "s54B" in sent and "Ms Jane Citizen" not in sent


def test_code_fences_are_stripped():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_reply(f"```text\n{LETTER}\n```"))

    with _client(handler) as client:
        assert draft_decision_letter(client, "d.pdf", ROWS, SUGGESTIONS) == LETTER


def test_letter_containing_redacted_text_is_discarded():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_reply(LETTER + "\nRegarding Ms Jane Citizen..."))

    with _client(handler) as client, pytest.raises(DecisionLetterError, match="discarded"):
        draft_decision_letter(client, "d.pdf", ROWS, SUGGESTIONS)


def test_file_name_with_redacted_text_is_not_sent():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = request.content.decode()
        return httpx.Response(200, json=_reply(LETTER))

    with _client(handler) as client:
        draft_decision_letter(client, "Ms Jane Citizen complaint.pdf", ROWS, SUGGESTIONS)
    assert "Jane Citizen" not in seen["body"]
    assert "[Document title]" in seen["body"]


def test_agentaus_errors_are_passed_on():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="bad key")

    with _client(handler) as client, pytest.raises(AgentausError, match="401"):
        draft_decision_letter(client, "d.pdf", ROWS, SUGGESTIONS)


# ---- leak check ----


def test_leak_check_ignores_rejected_suggestions_and_whitespace():
    letter = "We consulted the Department of Finance. Contact: 0412  345\n678."
    assert find_leaked_text(letter, SUGGESTIONS) == ["0412 345 678"]


def test_leak_check_catches_approved_text_added_by_hand():
    letter = "Please contact Ms Jane Citizen on 0412 345 678."
    assert find_leaked_text(letter, SUGGESTIONS) == ["0412 345 678", "Ms Jane Citizen"]
