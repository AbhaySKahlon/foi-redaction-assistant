import pymupdf
from conftest import make_pdf

from foi_redact.models import Box, Category, Exemption, Source, Suggestion
from foi_redact.names import follow_up_mentions, surname_of


def test_surname_of():
    assert surname_of("Ms Priya Ramanathan") == "Ramanathan"
    assert surname_of("Dr. Tom Lee") == "Lee"
    assert surname_of("Ramanathan's") == "Ramanathan"
    assert surname_of("0412 345 678") is None
    assert surname_of("stress leave") is None  # not capitalised: not a name
    assert surname_of("Ms Li") is None  # too short to search safely
    assert surname_of("She") is None  # a pronoun, never a name to search for


def _flag(doc: pymupdf.Document, text: str) -> Suggestion:
    rects = doc[0].search_for(text)
    return Suggestion(
        page=0,
        text=text,
        category=Category.PERSONAL_IDENTIFIER,
        exemption=Exemption.S47F,
        reason="name",
        confidence=0.9,
        source=Source.AGENTAUS,
        boxes=[Box(x0=r.x0, y0=r.y0, x1=r.x1, y1=r.y1) for r in rects],
    )


def test_finds_later_mentions_but_not_lookalikes():
    pdf = make_pdf(
        "Ms Priya Ramanathan applied.\n"
        "Ms Ramanathan lodged a complaint. Ramanathan's partner called.\n"
        "The Ramanathanville office and ramanathan@example.com are unrelated."
    )
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        parent = _flag(doc, "Ms Priya Ramanathan")
        [follow_up] = follow_up_mentions(doc, [parent])

    assert follow_up.text == "Ramanathan" and follow_up.source == Source.NAME_FOLLOW_UP
    assert len(follow_up.boxes) == 2  # "Ms Ramanathan" and "Ramanathan's" only
    assert "Ms Priya Ramanathan" in follow_up.reason


def test_nothing_added_when_every_mention_is_covered():
    pdf = make_pdf("Ms Priya Ramanathan applied on Monday.")
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        assert follow_up_mentions(doc, [_flag(doc, "Ms Priya Ramanathan")]) == []


def test_ignores_non_name_findings():
    pdf = make_pdf("Stress Leave was taken. Stress Leave again.")
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        health = _flag(doc, "Stress Leave").model_copy(update={"category": Category.HEALTH})
        assert follow_up_mentions(doc, [health]) == []


def test_punctuation_after_a_covered_name_is_not_a_new_mention():
    pdf = make_pdf("A complaint from Ms Priya Ramanathan, a grant applicant.")
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        assert follow_up_mentions(doc, [_flag(doc, "Priya Ramanathan")]) == []
