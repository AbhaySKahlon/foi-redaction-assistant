import pymupdf
from conftest import make_pdf

from foi_redact.extract import locate
from foi_redact.merge import drop_covered, merge_findings
from foi_redact.models import Category, Decision, Exemption, Finding, Source, Suggestion
from foi_redact.pipeline import scan_pdf
from foi_redact.redact import apply_redactions
from foi_redact.schedule import build_schedule, schedule_to_csv


def _text(pdf: bytes) -> str:
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        return "".join(page.get_text() for page in doc)


def test_scan_without_agentaus_finds_rule_matches(sample_pdf):
    result = scan_pdf(sample_pdf)
    found = {s.text for s in result.suggestions}
    assert {"0412 345 678", "jane@example.com", "123 456 782"} <= found
    assert all(s.boxes for s in result.suggestions)
    assert result.page_count == 2


def test_redaction_removes_text_not_just_covers_it(sample_pdf):
    suggestions = scan_pdf(sample_pdf).suggestions
    for s in suggestions:
        s.decision = Decision.REJECTED if s.text == "jane@example.com" else Decision.APPROVED

    out = apply_redactions(sample_pdf, suggestions)
    text = _text(out)
    assert "0412 345 678" not in text
    assert "123 456 782" not in text
    assert "jane@example.com" in text  # rejected, so kept


def test_redaction_keeps_neighbouring_words():
    pdf = make_pdf("Call 0412 345 678 or at home; TFN 123 456 782 were given.")
    suggestions = scan_pdf(pdf).suggestions
    for s in suggestions:
        s.decision = Decision.APPROVED
    text = " ".join(_text(apply_redactions(pdf, suggestions)).split())
    assert "Call" in text and "or at home; TFN" in text and "were given." in text
    assert "0412" not in text and "782" not in text


def test_text_after_a_redaction_stays_where_it_was():
    """Guards against a PyMuPDF 2.x bug that slides following text under the black box.

    Checking extracted text is not enough: the words survive but render in the wrong place.
    """
    pdf = make_pdf("Ms Ramanathan lodged a complaint; Medicare 2123 45670 1 were included.")

    def positions(data: bytes) -> dict[str, float]:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            return {w[4]: w[0] for w in doc[0].get_text("words")}

    suggestions = _suggestions_for(pdf, "Ramanathan", "2123 45670 1")
    for s in suggestions:
        s.decision = Decision.APPROVED

    before, after = positions(pdf), positions(apply_redactions(pdf, suggestions, label=False))
    for word in ["Ms", "lodged", "complaint;", "were", "included."]:
        assert abs(before[word] - after[word]) < 0.5, word
    assert "Ramanathan" not in after


def test_redaction_clears_metadata(sample_pdf):
    out = apply_redactions(sample_pdf, [])
    with pymupdf.open(stream=out, filetype="pdf") as doc:
        assert not doc.metadata.get("author")


def _finding(text: str, confidence: float = 0.8) -> Finding:
    return Finding(
        page=0,
        text=text,
        category=Category.OTHER,
        exemption=Exemption.S47F,
        reason="r",
        confidence=confidence,
        source=Source.RULE,
    )


def test_merge_keeps_most_confident_duplicate():
    merged = merge_findings([_finding("0412 345 678", 0.5), _finding("0412  345 678", 0.9)])
    assert [m.confidence for m in merged] == [0.9]


def _suggestions_for(pdf: bytes, *texts: str) -> list[Suggestion]:
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        return [Suggestion(**_finding(t).model_dump(), boxes=locate(doc[0], t)) for t in texts]


def test_drop_covered_only_when_every_occurrence_is_covered():
    pdf = make_pdf("Ms Priya Ramanathan called.\nLater, Ms Ramanathan wrote again.")
    kept = drop_covered(_suggestions_for(pdf, "Priya Ramanathan", "Ramanathan"))
    assert {s.text for s in kept} == {"Priya Ramanathan", "Ramanathan"}  # 2nd mention matters

    pdf = make_pdf("Call me on 0412 345 678 today.")
    kept = drop_covered(_suggestions_for(pdf, "Call me on 0412 345 678", "0412 345 678"))
    assert [s.text for s in kept] == ["Call me on 0412 345 678"]


def test_schedule_marks_pages(sample_pdf):
    suggestions = scan_pdf(sample_pdf).suggestions
    for s in suggestions:
        s.decision = Decision.APPROVED
    rows = build_schedule("sample.pdf", 2, suggestions)
    assert rows[0].decision == "Release in part" and "s47F" in rows[0].exemptions
    assert rows[1].decision == "Release in full"
    assert schedule_to_csv(rows).startswith("Document,Page")
