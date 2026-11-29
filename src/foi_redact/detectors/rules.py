"""Rule-based detection of fixed-format Australian identifiers.

Fast, free and predictable. Where an identifier has a check digit we validate it,
which cuts false positives from random 9- or 11-digit numbers.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from ..models import Category, Exemption, Finding, Source


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def tfn_is_valid(number: str) -> bool:
    """Tax file number: 9 digits, weighted sum divisible by 11."""
    d = _digits(number)
    if len(d) != 9:
        return False
    weights = (1, 4, 3, 7, 5, 8, 6, 9, 10)
    return sum(int(c) * w for c, w in zip(d, weights, strict=True)) % 11 == 0


def abn_is_valid(number: str) -> bool:
    """Australian Business Number: 11 digits, ATO modulus-89 check."""
    d = _digits(number)
    if len(d) != 11:
        return False
    nums = [int(c) for c in d]
    nums[0] -= 1
    weights = (10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19)
    return sum(n * w for n, w in zip(nums, weights, strict=True)) % 89 == 0


def medicare_is_valid(number: str) -> bool:
    """Medicare card number: 10 digits (11 with the person's IRN), check digit in position 9."""
    d = _digits(number)
    if len(d) not in (10, 11) or d[0] not in "23456":
        return False
    weights = (1, 3, 7, 9, 1, 3, 7, 9)
    return sum(int(c) * w for c, w in zip(d[:8], weights, strict=True)) % 10 == int(d[8])


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: re.Pattern[str]
    category: Category
    exemption: Exemption
    reason: str
    confidence: float
    validator: Callable[[str], bool] | None = None


SEP = r"[ \-]?"

RULES: tuple[Rule, ...] = (
    Rule(
        name="email",
        pattern=re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b"),
        category=Category.CONTACT_DETAIL,
        exemption=Exemption.S47F,
        reason="Email address that may identify an individual",
        confidence=0.9,
    ),
    Rule(
        name="au_mobile",
        pattern=re.compile(rf"(?<!\d)(?:\+61{SEP}4|04)\d{{2}}{SEP}\d{{3}}{SEP}\d{{3}}(?!\d)"),
        category=Category.CONTACT_DETAIL,
        exemption=Exemption.S47F,
        reason="Mobile phone number of an individual",
        confidence=0.9,
    ),
    Rule(
        name="au_landline",
        pattern=re.compile(
            rf"(?<!\d)(?:\+61{SEP}[2378]|\(0[2378]\)|0[2378]){SEP}\d{{4}}{SEP}\d{{4}}(?!\d)"
        ),
        category=Category.CONTACT_DETAIL,
        exemption=Exemption.S47F,
        reason="Phone number; check whether it is a public office line before redacting",
        confidence=0.6,
    ),
    Rule(
        name="tfn",
        pattern=re.compile(rf"(?<!\d)\d{{3}}{SEP}\d{{3}}{SEP}\d{{3}}(?!\d)"),
        category=Category.PERSONAL_IDENTIFIER,
        exemption=Exemption.S47F,
        reason="Tax file number (passes the TFN check digit)",
        confidence=0.95,
        validator=tfn_is_valid,
    ),
    Rule(
        name="medicare",
        pattern=re.compile(rf"(?<!\d)[2-6]\d{{3}}{SEP}\d{{5}}{SEP}\d(?:{SEP}\d)?(?!\d)"),
        category=Category.PERSONAL_IDENTIFIER,
        exemption=Exemption.S47F,
        reason="Medicare card number (passes the Medicare check digit)",
        confidence=0.95,
        validator=medicare_is_valid,
    ),
    Rule(
        name="abn",
        pattern=re.compile(rf"(?<!\d)\d{{2}}{SEP}\d{{3}}{SEP}\d{{3}}{SEP}\d{{3}}(?!\d)"),
        category=Category.FINANCIAL,
        exemption=Exemption.S47F,
        reason="ABN: company ABNs are public, but a sole trader's ABN can identify a person",
        confidence=0.4,
        validator=abn_is_valid,
    ),
)


def detect_with_rules(page: int, text: str) -> list[Finding]:
    findings: list[Finding] = []
    for rule in RULES:
        for match in rule.pattern.finditer(text):
            value = match.group(0)
            if rule.validator and not rule.validator(value):
                continue
            findings.append(
                Finding(
                    page=page,
                    text=value,
                    category=rule.category,
                    exemption=rule.exemption,
                    reason=rule.reason,
                    confidence=rule.confidence,
                    source=Source.RULE,
                )
            )
    return findings
