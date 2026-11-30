"""Safety net for names: find the other mentions of a person a detector already flagged.

Documents usually name someone in full once ("Ms Priya Ramanathan") and then by surname
("Ms Ramanathan lodged…"). If only the full name is redacted, the surname still identifies
the person. So for every flagged personal name we search the whole document for the
surname as a separate word and suggest each mention the existing boxes don't already cover.
"""

from __future__ import annotations

import re

import pymupdf

from .detectors.agentaus import NON_NAME_WORDS
from .merge import box_is_covered
from .models import Box, Category, Source, Suggestion

TITLES = {"mr", "mrs", "ms", "miss", "mx", "dr", "prof", "professor", "sir", "dame"}
NAME_WORD = re.compile(r"^[A-Z][a-zA-Z'’\-]+$")
POSSESSIVE = re.compile(r"['’]s$")


def surname_of(text: str) -> str | None:
    """'Ms Priya Ramanathan' -> 'Ramanathan'. None if `text` doesn't look like a name."""
    words = [w.strip(".,") for w in text.split()]
    words = [w for w in words if w.lower() not in TITLES]
    if not words or not all(NAME_WORD.match(w) for w in words):
        return None
    surname = POSSESSIVE.sub("", words[-1])
    if surname.lower() in NON_NAME_WORDS:
        return None  # "She" is a pronoun, not a name to search for
    return surname if len(surname) >= 3 else None


def _matches(word: str, surname: str) -> bool:
    cleaned = POSSESSIVE.sub("", word.strip('.,;:!?()"“”'))
    return cleaned == surname  # case-sensitive: names are capitalised; "grant" != "Grant"


def follow_up_mentions(doc: pymupdf.Document, suggestions: list[Suggestion]) -> list[Suggestion]:
    """New suggestions for uncovered surname mentions, one per page per person."""
    people = [
        (s, surname)
        for s in suggestions
        if s.category == Category.PERSONAL_IDENTIFIER and (surname := surname_of(s.text))
    ]
    existing = [(s.page, b) for s in suggestions for b in s.boxes]

    added: list[Suggestion] = []
    seen: set[tuple[int, str]] = set()
    for parent, surname in people:
        for page in doc:
            if (page.number, surname) in seen:
                continue
            seen.add((page.number, surname))
            boxes = [
                # Box just the surname: the word's own box includes punctuation like
                # "Ramanathan," and would then look uncovered next to an existing box.
                Box(x0=r.x0, y0=r.y0, x1=r.x1, y1=r.y1)
                for w in page.get_text("words")
                if _matches(w[4], surname)
                for r in page.search_for(surname, clip=pymupdf.Rect(w[:4]))[:1]
            ]
            uncovered = [
                b
                for b in boxes
                if not any(p == page.number and box_is_covered(b, e) for p, e in existing)
            ]
            if uncovered:
                added.append(
                    Suggestion(
                        page=page.number,
                        text=surname,
                        category=Category.PERSONAL_IDENTIFIER,
                        exemption=parent.exemption,
                        reason=f"Another mention of {parent.text}, flagged elsewhere",
                        confidence=round(min(parent.confidence, 0.85), 2),
                        source=Source.NAME_FOLLOW_UP,
                        boxes=uncovered,
                    )
                )
    return added
