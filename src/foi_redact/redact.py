"""Apply approved redactions so the text is really removed, not just covered."""

from __future__ import annotations

import pymupdf

from .extract import open_pdf
from .models import Decision, Suggestion

EDGE_INSET = 1.0  # points trimmed from each side of a box before redacting


def apply_redactions(data: bytes, suggestions: list[Suggestion], label: bool = True) -> bytes:
    """Return a new PDF with every APPROVED suggestion removed.

    - `apply_redactions` deletes the underlying text and the covered parts of images.
    - Document metadata (author, title, XMP) is wiped, since it can hold names too.
    - With `label=True`, each box shows its exemption (e.g. "s47F"), as FOI practice expects.
    """
    approved = [s for s in suggestions if s.decision == Decision.APPROVED]

    with open_pdf(data) as doc:
        touched: set[int] = set()
        for s in approved:
            page = doc[s.page]
            for b in s.boxes:
                # Inset slightly: search boxes touch the neighbouring letters, and
                # apply_redactions removes any character the box overlaps.
                rect = pymupdf.Rect(b.x0, b.y0, b.x1, b.y1) + (EDGE_INSET, 1, -EDGE_INSET, -1)
                page.add_redact_annot(
                    rect,
                    text=s.exemption.value if label else None,
                    fontsize=6,
                    text_color=(1, 1, 1),
                    fill=(0, 0, 0),
                )
            touched.add(s.page)

        for index in touched:
            doc[index].apply_redactions()

        doc.set_metadata({})
        doc.del_xml_metadata()
        return doc.tobytes(garbage=4, deflate=True, clean=True)
