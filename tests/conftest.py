import pymupdf
import pytest


def make_pdf(*pages: str) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page(width=595, height=842)
        page.insert_textbox(pymupdf.Rect(56, 56, 539, 786), text, fontsize=11, fontname="helv")
    doc.set_metadata({"author": "Jane Citizen", "title": "Test"})
    data = doc.tobytes()
    doc.close()
    return data


@pytest.fixture
def sample_pdf() -> bytes:
    return make_pdf(
        "Contact Ms Jane Citizen on 0412 345 678 or jane@example.com.\nHer TFN is 123 456 782.",
        "Nothing sensitive on this page.",
    )
