"""Settings loaded from the environment (and a local .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


class ConfigError(RuntimeError):
    """Raised when a required setting is missing."""


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str = "https://agentaus.com.au"
    timeout_seconds: float = 300.0


def agentaus_configured() -> bool:
    """True when an API key is available, so the app can offer the Agentaus detector."""
    return bool(os.getenv("AGENTAUS_API_KEY", "").strip())


def get_settings() -> Settings:
    """Read settings, failing clearly if the API key is missing."""
    api_key = os.getenv("AGENTAUS_API_KEY", "").strip()
    if not api_key:
        raise ConfigError(
            "AGENTAUS_API_KEY is not set. Copy .env.example to .env and add your key."
        )
    return Settings(
        api_key=api_key,
        base_url=os.getenv("AGENTAUS_BASE_URL", "https://agentaus.com.au").rstrip("/"),
        timeout_seconds=float(os.getenv("AGENTAUS_TIMEOUT_SECONDS", "300")),
    )
