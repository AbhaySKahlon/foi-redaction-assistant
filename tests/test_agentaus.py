import json

import httpx
import pytest

from foi_redact.agentaus_client import AgentausClient, AgentausError
from foi_redact.config import Settings
from foi_redact.detectors.agentaus import parse_findings
from foi_redact.models import Exemption, Source

PAGE = "Ms Jane Citizen was on stress leave in March. The budget is $2m."


def _reply(content: str) -> dict:
    return {"choices": [{"index": 0, "message": {"role": "assistant", "content": content}}]}


def _client(handler) -> AgentausClient:
    return AgentausClient(
        Settings(api_key="test-key"),
        transport=httpx.MockTransport(handler),
        backoff_seconds=0,
    )


# ---- parsing ----


def test_parses_fenced_json_and_keeps_text_on_page():
    reply = (
        '```json\n{"findings": [{"text": "was on stress leave in March", "category": "health",'
        ' "exemption": "s47F", "reason": "Health of a named person", "confidence": 0.8}]}\n```'
    )
    [finding] = parse_findings(reply, page=0, page_text=PAGE)
    assert finding.exemption is Exemption.S47F
    assert finding.source is Source.AGENTAUS


def test_drops_hallucinated_text_and_bad_items():
    reply = json.dumps(
        {
            "findings": [
                {
                    "text": "not on the page",
                    "category": "health",
                    "exemption": "s47F",
                    "reason": "x",
                    "confidence": 0.9,
                },
                {
                    "text": "Jane Citizen",
                    "category": "health",
                    "exemption": "s99",
                    "reason": "bad exemption",
                    "confidence": 0.9,
                },
            ]
        }
    )
    assert parse_findings(reply, page=0, page_text=PAGE) == []


def test_drops_pronouns_and_ordinary_words():
    page = "She advised the minister. Jane Citizen was on stress leave."
    reply = json.dumps(
        {
            "findings": [
                {
                    "text": "She",
                    "category": "personal_identifier",
                    "exemption": "s47F",
                    "reason": "x",
                    "confidence": 0.9,
                },
                {
                    "text": "she",
                    "category": "personal_identifier",
                    "exemption": "s47F",
                    "reason": "x",
                    "confidence": 0.9,
                },
                {
                    "text": "advised",
                    "category": "personal_identifier",
                    "exemption": "s47F",
                    "reason": "x",
                    "confidence": 0.9,
                },
                {
                    "text": "Jane Citizen",
                    "category": "personal_identifier",
                    "exemption": "s47F",
                    "reason": "x",
                    "confidence": 0.9,
                },
            ]
        }
    )
    assert [f.text for f in parse_findings(reply, page=0, page_text=page)] == ["Jane Citizen"]


def test_unparseable_reply_gives_no_findings():
    assert parse_findings("Sorry, I can't help with that.", page=0, page_text=PAGE) == []


# ---- client ----


def test_client_sends_expected_request():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_reply('{"findings": []}'))

    with _client(handler) as client:
        assert client.chat("system", "user") == '{"findings": []}'

    assert seen["url"].endswith("/api/v1/chat/completions")
    assert seen["headers"]["authorization"] == "Bearer test-key"
    assert seen["headers"]["accept"] == "*/*"  # text/event-stream gets HTTP 406
    assert seen["body"]["system_prompt_overwrite"] is True
    assert seen["body"]["stream"] is False


def test_client_retries_then_succeeds():
    calls = iter([httpx.Response(503), httpx.Response(200, json=_reply("ok"))])
    with _client(lambda request: next(calls)) as client:
        assert client.chat("s", "u") == "ok"


def test_client_gives_up_on_client_error():
    with _client(lambda request: httpx.Response(401, text="bad key")) as client:
        with pytest.raises(AgentausError, match="401"):
            client.chat("s", "u")
