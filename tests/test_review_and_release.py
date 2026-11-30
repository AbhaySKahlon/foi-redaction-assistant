import pymupdf
import pytest
from conftest import make_pdf

from foi_redact.models import Box, Category, Decision, Exemption, Source, Suggestion
from foi_redact.pipeline import scan_pdf
from foi_redact.release import build_release_package, find_leaks
from foi_redact.review import (
    _overlaps,
    context,
    manual_suggestion,
    number_suggestions,
    page_lines,
    pending_by_page,
    place_label,
    set_decisions,
)


def test_context_highlights_text_with_surroundings():
    page = "Please call   Jane on\n0412 345 678 after five."
    assert context(page, "0412 345 678", width=10) == "…l Jane on **0412 345 678** after fiv…"
    assert context(page, "0412 345 678", width=100) == (
        "Please call Jane on **0412 345 678** after five."
    )
    assert context(page, "not there") == "not there"


def test_bulk_decisions_respect_filters(sample_pdf):
    suggestions = scan_pdf(sample_pdf).suggestions
    changed = set_decisions(
        suggestions, Decision.APPROVED, source=Source.RULE, min_confidence=0.95, page=0
    )
    assert {s.text for s in changed} == {"123 456 782"}  # only the check-digit TFN is ≥ 95%
    assert pending_by_page(suggestions, 2) == [len(suggestions) - 1, 0]

    set_decisions(suggestions, Decision.REJECTED)  # only touches pending ones
    assert next(s for s in suggestions if s.text == "123 456 782").decision == Decision.APPROVED


def _suggestion(text: str, *boxes: Box) -> Suggestion:
    return Suggestion(
        page=0,
        text=text,
        category=Category.OTHER,
        exemption=Exemption.S47F,
        reason="test",
        confidence=0.9,
        source=Source.MANUAL,
        boxes=list(boxes),
    )


def test_number_suggestions_orders_by_reading_position():
    top = _suggestion("top", Box(x0=200, y0=50, x1=260, y1=60))
    left = _suggestion("left", Box(x0=10, y0=100, x1=70, y1=110))
    right = _suggestion("right", Box(x0=150, y0=100, x1=210, y1=110))
    numbered = number_suggestions([right, top, left])
    assert [s.text for _, s in numbered] == ["top", "left", "right"]
    assert [n for n, _ in numbered] == [1, 2, 3]


def test_number_suggestions_puts_boxless_last():
    with_box = _suggestion("with box", Box(x0=10, y0=100, x1=70, y1=110))
    boxless = _suggestion("no box")
    numbered = number_suggestions([boxless, with_box])
    assert [s.text for _, s in numbered] == ["with box", "no box"]
    assert [n for n, _ in numbered] == [1, 2]


def test_place_label_above_when_free():
    box = Box(x0=100, y0=100, x1=200, y1=110)
    label = place_label(box, (20, 8), [])
    assert label.x0 == box.x0  # aligned to the box's left edge
    assert label.y1 <= box.y0  # just above the box


def test_place_label_below_when_text_is_above():
    box = Box(x0=100, y0=100, x1=200, y1=110)
    above = Box(x0=90, y0=80, x1=210, y1=95)  # a word directly above the box
    label = place_label(box, (20, 8), [above])
    assert label.y0 >= box.y1  # below the box
    assert not _overlaps(label, above)


def test_place_label_never_overlaps_an_obstacle():
    box = Box(x0=100, y0=100, x1=200, y1=110)
    obstacle = Box(x0=0, y0=0, x1=300, y1=95)  # blocks the whole area above the box
    label = place_label(box, (20, 8), [obstacle])
    assert not _overlaps(label, obstacle)


def test_page_lines_and_whole_line_redaction():
    pdf = make_pdf("First line is fine.\nSecond line names Jane Citizen.\nThird line is fine.")
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        lines = page_lines(doc, 0)
    assert [line.text for line in lines] == [
        "First line is fine.",
        "Second line names Jane Citizen.",
        "Third line is fine.",
    ]
    line = lines[1]
    manual = manual_suggestion(0, line.text, [line.box], Exemption.S47F, "")
    assert manual.decision == Decision.APPROVED and manual.reason == "Added by officer"

    package = build_release_package("t.pdf", pdf, 1, [manual])
    text = " ".join(pymupdf.open(stream=package.redacted_pdf, filetype="pdf")[0].get_text().split())
    assert "Jane Citizen" not in text
    assert "First line is fine." in text and "Third line is fine." in text
    assert package.safe_to_release


def test_release_package_contents(sample_pdf):
    suggestions = scan_pdf(sample_pdf).suggestions
    set_decisions(suggestions, Decision.APPROVED)
    package = build_release_package("sample.pdf", sample_pdf, 2, suggestions)

    assert package.safe_to_release
    assert package.redacted_pdf.startswith(b"%PDF")
    assert "Release in part" in package.schedule_csv
    log = package.decision_log_csv
    assert log.startswith("Document,Page,Decision") and "0412 345 678" in log


def test_export_refuses_pending(sample_pdf):
    suggestions = scan_pdf(sample_pdf).suggestions
    with pytest.raises(ValueError, match="decision"):
        build_release_package("sample.pdf", sample_pdf, 2, suggestions)


def test_find_leaks_flags_unredacted_approved_text(sample_pdf):
    suggestions = scan_pdf(sample_pdf).suggestions
    set_decisions(suggestions, Decision.APPROVED)
    # The original, unredacted PDF must show every approved item as a leak.
    assert len(find_leaks(sample_pdf, suggestions)) == len(suggestions)


def _image_only_pdf() -> bytes:
    """A page with no text layer, like a scan."""
    src = pymupdf.open(stream=make_pdf("Alan Whitfield, 0433 222 111"), filetype="pdf")
    picture = src[0].get_pixmap(dpi=72)
    scan = pymupdf.open()
    scan.new_page(width=595, height=842).insert_image(scan[0].rect, pixmap=picture)
    return scan.tobytes()


def test_unreadable_page_is_never_marked_for_release():
    pdf = _image_only_pdf()
    result = scan_pdf(pdf)
    assert result.unchecked_pages == {0: "no text layer (scanned?)"}

    package = build_release_package(
        "scan.pdf", pdf, 1, result.suggestions, unchecked_pages=result.unchecked_pages
    )
    assert "MANUAL REVIEW REQUIRED" in package.schedule_csv
    assert "Release in full" not in package.schedule_csv
    assert package.unchecked_pages == {0: "no text layer (scanned?)"}


def test_agentaus_failure_marks_page_unchecked(sample_pdf):
    import httpx

    from foi_redact.agentaus_client import AgentausClient
    from foi_redact.config import Settings

    failing = AgentausClient(
        Settings(api_key="x"), transport=httpx.MockTransport(lambda r: httpx.Response(401))
    )
    result = scan_pdf(sample_pdf, failing)
    assert set(result.unchecked_pages) == {0, 1}
    assert any(s.text == "0412 345 678" for s in result.suggestions)  # rules still ran
