import json

import httpx
import pymupdf
import pytest
from conftest import make_pdf

from foi_redact.agentaus_client import AgentausClient
from foi_redact.config import Settings
from foi_redact.extract import locate
from foi_redact.models import (
    Category,
    Decision,
    Exemption,
    Recommendation,
    SecondOpinion,
    Source,
    Suggestion,
)
from foi_redact.redact import apply_redactions
from foi_redact.release import build_release_package
from foi_redact.second_opinion import (
    SecondOpinionError,
    apply_narrower,
    build_request,
    get_second_opinion,
    parse_opinion,
)

PAGE = "Ms Jane Citizen was on stress leave in February. The budget is $2m."


def _reply(content: str) -> dict:
    return {"choices": [{"index": 0, "message": {"role": "assistant", "content": content}}]}


def _client(handler) -> AgentausClient:
    return AgentausClient(
        Settings(api_key="test-key"),
        transport=httpx.MockTransport(handler),
        backoff_seconds=0,
    )


def _suggestion(
    text: str = "she was on stress leave in February", *, exemption=Exemption.S47F
) -> Suggestion:
    return Suggestion(
        page=0,
        text=text,
        category=Category.HEALTH,
        exemption=exemption,
        reason="Health of a named person",
        confidence=0.8,
        source=Source.AGENTAUS,
    )


def _located(pdf: bytes, text: str) -> Suggestion:
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        return Suggestion(
            page=0,
            text=text,
            category=Category.HEALTH,
            exemption=Exemption.S47F,
            reason="Health of a named person",
            confidence=0.8,
            source=Source.AGENTAUS,
            boxes=locate(doc[0], text),
        )


def _text(pdf: bytes) -> str:
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        return " ".join(page.get_text() for page in doc)


# ---- request and parsing ----


def test_request_contains_page_and_exemption_label():
    request = build_request(_suggestion(), PAGE, [])
    assert PAGE in request
    assert "Personal privacy" in request  # s47F label
    assert "she was on stress leave in February" in request


def test_request_lists_other_suggestions_on_the_same_page_only():
    target = _suggestion()
    same_page = _suggestion(text="Jane Citizen")
    other_page = _suggestion(text="Tom Lee").model_copy(update={"page": 1})
    request = build_request(target, PAGE, [target, same_page, other_page])
    assert "Jane Citizen (s47F, pending)" in request
    assert "Tom Lee" not in request


def test_get_second_opinion_parses_fenced_json():
    reply = (
        '```json\n{"recommendation": "redact_less",'
        ' "summary": "Narrower wording still protects her",'
        ' "case_for_redacting": "It names her health",'
        ' "case_for_releasing": "Stress leave is not sensitive",'
        ' "public_interest": "", "narrower_text": "stress leave"}\n```'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_reply(reply))

    with _client(handler) as client:
        opinion = get_second_opinion(client, _suggestion(), PAGE, [])
    assert opinion.recommendation is Recommendation.REDACT_LESS
    assert opinion.narrower_text == "stress leave"


def test_narrower_text_outside_or_equal_to_original_is_rejected():
    base = {
        "recommendation": "redact_less",
        "summary": "s",
        "case_for_redacting": "a",
        "case_for_releasing": "b",
        "public_interest": "",
    }
    outside = parse_opinion(
        json.dumps({**base, "narrower_text": "stress leave in March"}),
        _suggestion(),
    )
    assert outside.narrower_text is None
    same = parse_opinion(
        json.dumps({**base, "narrower_text": "she was on stress leave in February"}),
        _suggestion(),
    )
    assert same.narrower_text is None


def test_no_public_interest_for_s42():
    reply = json.dumps(
        {
            "recommendation": "redact",
            "summary": "Privileged advice",
            "case_for_redacting": "Legal advice",
            "case_for_releasing": "The public should know",
            "public_interest": "The public should know",
            "narrower_text": None,
        }
    )
    opinion = parse_opinion(reply, _suggestion(exemption=Exemption.S42))
    assert opinion.public_interest == ""


def test_prose_or_invalid_recommendation_raises():
    with pytest.raises(SecondOpinionError):
        parse_opinion("I think you should redact it.", _suggestion())
    with pytest.raises(SecondOpinionError):
        parse_opinion(
            json.dumps(
                {
                    "recommendation": "maybe",
                    "summary": "s",
                    "case_for_redacting": "a",
                    "case_for_releasing": "b",
                }
            ),
            _suggestion(),
        )


# ---- applying the narrower text ----


def test_apply_narrower_shrinks_redaction():
    pdf = make_pdf("she was on stress leave in February.")
    suggestion = _located(pdf, "she was on stress leave in February")
    suggestion.second_opinion = SecondOpinion(
        recommendation=Recommendation.REDACT_LESS,
        summary="Narrower wording still protects her",
        case_for_redacting="It names her health",
        case_for_releasing="Stress leave is not sensitive",
        narrower_text="stress leave",
    )
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        assert apply_narrower(suggestion, doc[0]) is True
    assert suggestion.text == "stress leave"
    assert (
        "narrowed from 'she was on stress leave in February' after second opinion"
        in suggestion.reason
    )

    suggestion.decision = Decision.APPROVED
    text = _text(apply_redactions(pdf, [suggestion]))
    assert "stress leave" not in text
    assert "in February" in text


def test_apply_narrower_never_reaches_identical_phrase_elsewhere():
    pdf = make_pdf(
        "she was on stress leave in February. Her colleague was also on stress leave in March."
    )
    suggestion = _located(pdf, "she was on stress leave in February")
    suggestion.second_opinion = SecondOpinion(
        recommendation=Recommendation.REDACT_LESS,
        summary="Narrower wording still protects her",
        case_for_redacting="It names her health",
        case_for_releasing="Stress leave is not sensitive",
        narrower_text="stress leave",
    )
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        assert apply_narrower(suggestion, doc[0]) is True
        assert len(suggestion.boxes) == 1  # only the occurrence inside the original box

    suggestion.decision = Decision.APPROVED
    text = _text(apply_redactions(pdf, [suggestion]))
    assert "in February" in text
    assert text.count("stress leave") == 1  # the other occurrence is untouched


# ---- decision log ----


def test_decision_log_includes_opinion():
    pdf = make_pdf("she was on stress leave in February.")
    suggestion = _located(pdf, "she was on stress leave in February")
    suggestion.decision = Decision.APPROVED
    suggestion.second_opinion = SecondOpinion(
        recommendation=Recommendation.REDACT_LESS,
        summary="Narrower wording still protects her",
        case_for_redacting="It names her health",
        case_for_releasing="Stress leave is not sensitive",
        narrower_text="stress leave",
    )
    package = build_release_package("t.pdf", pdf, 1, [suggestion])
    log = package.decision_log_csv
    assert "Second opinion" in log
    assert "redact_less: Narrower wording still protects her" in log
