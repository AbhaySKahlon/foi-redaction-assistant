"""Minimal client for the Agentaus chat completions API.

API notes (from Trellis's API doc and the Agentaus connector for Claude Code):
- POST {base_url}/api/v1/chat/completions with `Authorization: Bearer <key>`.
- OpenAI-style body: `messages`, `stream`. The reply text is at choices[0].message.content.
- Send `system_prompt_overwrite: true` with a system message, or Agentaus uses its own
  (much longer) persona prompt instead of ours.
- Agentaus answers 406 to `Accept: text/event-stream`, so we send `Accept: */*`.
- Context window is 131,072 tokens and there is no prompt caching: send one page at a time.
"""

from __future__ import annotations

import time

import httpx

from .config import Settings, get_settings

RETRY_STATUSES = {429, 500, 502, 503, 504, 520, 522, 524}


class AgentausError(RuntimeError):
    """The API call failed after retries, or returned something unusable."""


class AgentausClient:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        max_retries: int = 2,
        backoff_seconds: float = 2.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._max_retries = max_retries
        self._backoff = backoff_seconds
        self._http = httpx.Client(
            base_url=self._settings.base_url,
            timeout=httpx.Timeout(self._settings.timeout_seconds, connect=30.0),
            headers={
                "Authorization": f"Bearer {self._settings.api_key}",
                "Content-Type": "application/json",
                "Accept": "*/*",
            },
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> AgentausClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def chat(self, system: str, user: str) -> str:
        """Send one system + user message and return the reply text."""
        payload = {
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "system_prompt_overwrite": True,
        }
        last_error = "unknown error"
        for attempt in range(self._max_retries + 1):
            try:
                response = self._http.post("/api/v1/chat/completions", json=payload)
            except httpx.TransportError as exc:  # timeouts, dropped connections
                last_error = f"{type(exc).__name__}: {exc}"
            else:
                if response.status_code == 200:
                    return _reply_text(response)
                if response.status_code not in RETRY_STATUSES:
                    raise AgentausError(
                        f"Agentaus returned HTTP {response.status_code}: {response.text[:300]}"
                    )
                last_error = f"HTTP {response.status_code}"
            if attempt < self._max_retries:
                time.sleep(self._backoff * (2**attempt))
        raise AgentausError(f"Agentaus request failed after retries ({last_error})")


def _reply_text(response: httpx.Response) -> str:
    try:
        data = response.json()
        content = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise AgentausError(f"Unexpected Agentaus response shape: {response.text[:300]}") from exc
    if not isinstance(content, str) or not content.strip():
        raise AgentausError("Agentaus returned an empty reply")
    return content
