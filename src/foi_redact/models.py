"""Data types shared across the pipeline."""

from __future__ import annotations

import uuid
from enum import StrEnum

from pydantic import BaseModel, Field


class Category(StrEnum):
    PERSONAL_IDENTIFIER = "personal_identifier"
    CONTACT_DETAIL = "contact_detail"
    HEALTH = "health"
    FINANCIAL = "financial"
    COMMERCIAL = "commercial"
    LEGAL_ADVICE = "legal_advice"
    DELIBERATIVE = "deliberative"
    OTHER = "other"


class Exemption(StrEnum):
    """Freedom of Information Act 1982 (Cth) provisions the tool can suggest."""

    S33 = "s33"
    S37 = "s37"
    S42 = "s42"
    S45 = "s45"
    S47C = "s47C"
    S47E = "s47E"
    S47F = "s47F"
    S47G = "s47G"


EXEMPTION_LABELS: dict[Exemption, str] = {
    Exemption.S33: "National security, defence or international relations",
    Exemption.S37: "Law enforcement and public safety",
    Exemption.S42: "Legal professional privilege",
    Exemption.S45: "Material obtained in confidence",
    Exemption.S47C: "Deliberative processes",
    Exemption.S47E: "Certain operations of agencies",
    Exemption.S47F: "Personal privacy",
    Exemption.S47G: "Business information",
}


class Source(StrEnum):
    RULE = "rule"
    AGENTAUS = "agentaus"
    NAME_FOLLOW_UP = "name_follow_up"  # other mentions of a name another detector found
    MANUAL = "manual"


class Decision(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Recommendation(StrEnum):
    REDACT = "redact"
    REDACT_LESS = "redact_less"
    RELEASE = "release"


class SecondOpinion(BaseModel):
    """Agentaus's advice on one suggestion. It is advice only; the officer still decides."""

    recommendation: Recommendation
    summary: str = Field(min_length=1)
    case_for_redacting: str
    case_for_releasing: str
    public_interest: str = ""
    narrower_text: str | None = None


class Box(BaseModel):
    """A rectangle on a PDF page, in PDF points."""

    x0: float
    y0: float
    x1: float
    y1: float


class Finding(BaseModel):
    """Something a detector flagged on one page, before it is located on the page."""

    page: int = Field(ge=0, description="0-based page index")
    text: str = Field(min_length=1)
    category: Category
    exemption: Exemption
    reason: str
    confidence: float = Field(ge=0.0, le=1.0)
    source: Source


class Suggestion(Finding):
    """A located finding the officer can approve or reject."""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    boxes: list[Box] = Field(default_factory=list)
    decision: Decision = Decision.PENDING
    second_opinion: SecondOpinion | None = None
