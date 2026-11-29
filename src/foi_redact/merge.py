"""Combine findings from several detectors without duplicates."""

from __future__ import annotations

from .models import Box, Finding, Suggestion


def _key(text: str) -> str:
    return " ".join(text.split()).lower()


def merge_findings(findings: list[Finding]) -> list[Finding]:
    """Keep one finding per page and text: the most confident one."""
    best: dict[tuple[int, str], Finding] = {}
    for f in findings:
        key = (f.page, _key(f.text))
        if key not in best or f.confidence > best[key].confidence:
            best[key] = f
    return sorted(best.values(), key=lambda f: (f.page, -f.confidence))


def box_is_covered(inner: Box, outer: Box, tolerance: float = 1.0) -> bool:
    return (
        inner.x0 >= outer.x0 - tolerance
        and inner.y0 >= outer.y0 - tolerance
        and inner.x1 <= outer.x1 + tolerance
        and inner.y1 <= outer.y1 + tolerance
    )


def drop_covered(suggestions: list[Suggestion]) -> list[Suggestion]:
    """Drop a suggestion only when EVERY place it occurs is already inside another's box.

    Comparing positions, not text, matters: "Ramanathan" inside "Priya Ramanathan" is
    covered there, but "Ms Ramanathan" two lines later is not, so it must be kept.
    """
    kept = []
    for s in suggestions:
        others = [o for o in suggestions if o is not s and o.page == s.page]
        covered = all(
            any(box_is_covered(box, other_box) for o in others for other_box in o.boxes)
            for box in s.boxes
        )
        if not covered:
            kept.append(s)
    return kept
