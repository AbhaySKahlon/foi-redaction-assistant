"""Generate synthetic FOI-style PDFs for development and demos.

Every name, number and detail here is invented. Never put real documents in this repo.
The identifiers use valid check digits so the rule detector fires on them.

    python scripts/make_samples.py
"""

from __future__ import annotations

from pathlib import Path

import pymupdf

OUT = Path(__file__).resolve().parent.parent / "samples"

DOCS: dict[str, list[str]] = {
    "briefing_note.pdf": [
        """MINISTERIAL BRIEFING NOTE - OFFICIAL: Sensitive
Department of Regional Services
Subject: Complaint about the Northgate community grants round

Purpose
To brief the Minister on a complaint received from Ms Priya Ramanathan, a grant applicant
from Northgate.

Background
Ms Ramanathan lodged a complaint on 3 March. She can be reached on 0412 345 678 or at
priya.ramanathan@examplemail.com.au. She advised that she was on stress leave in February
and missed the clarification deadline, and asked that this be taken into account.

Her tax file number 123 456 782 and Medicare number 2123 45670 1 were included in her
attachments in error and should not have been collected.

Contact officer: Daniel Okafor, Assistant Director, Grants Branch, (02) 6123 4567.""",
        """Legal position
Legal advice from the Australian Government Solicitor dated 14 March recommends that the
Department reassess the application, as the clarification deadline was not clearly published.

Commercial information
The panel's preferred supplier, Bluegum Analytics Pty Ltd (ABN 51 824 753 556), quoted a unit
price of $182.40 per assessment, which is below its published rate.

Recommendation
That the Minister note the complaint and agree to an independent reassessment.
Draft view from the branch: the original decision was probably wrong and the guidelines need
rewriting before the next round.""",
    ],
    "email_chain.pdf": [
        """From: Daniel Okafor (Grants Branch)
To: Mei Lin Zhou (Legal)
Date: 15 March
Subject: RE: Northgate complaint

Mei Lin,

Thanks for the advice. Ms Ramanathan's partner, Tom Ramanathan, also called our hotline from
0498 765 432 to say their daughter has been unwell and the family is under financial strain.

I have not replied yet. Let me know if you think we should settle before the review.

Daniel""",
    ],
}


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for name, pages in DOCS.items():
        doc = pymupdf.open()
        for text in pages:
            page = doc.new_page(width=595, height=842)  # A4
            page.insert_textbox(
                pymupdf.Rect(56, 56, 539, 786), text, fontsize=10.5, fontname="helv"
            )
        doc.set_metadata({"author": "Synthetic sample", "title": name})
        doc.save(OUT / name)
        doc.close()
        print(f"wrote {OUT / name}")

    write_scanned_sample(OUT / "scanned_letter.pdf")


def write_scanned_sample(path: Path) -> None:
    """A page that is only a picture of text, like a scan: there is no text layer to read.

    The app can't check it yet (OCR is on the roadmap) and must warn the officer.
    """
    text_doc = pymupdf.open()
    page = text_doc.new_page(width=595, height=842)
    page.insert_textbox(
        pymupdf.Rect(56, 56, 539, 786),
        "Dear Sir,\n\nMy name is Alan Whitfield and my mobile is 0433 222 111.\n"
        "I request access to all documents about my grant application.",
        fontsize=12,
        fontname="helv",
    )
    image = page.get_pixmap(dpi=100, colorspace=pymupdf.csGRAY).tobytes("png")
    text_doc.close()

    scan = pymupdf.open()
    scan.new_page(width=595, height=842).insert_image(pymupdf.Rect(0, 0, 595, 842), stream=image)
    scan.save(path, garbage=4, deflate=True)
    scan.close()
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
