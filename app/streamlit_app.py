"""Review screen. A thin layer: all real logic lives in the foi_redact package.

    streamlit run app/streamlit_app.py

Streamlit re-runs this whole file on every click, so scan results and decisions live in
st.session_state, and Agentaus is only called when the officer presses "Scan".
"""

from __future__ import annotations

import pymupdf
import streamlit as st

from foi_redact.agentaus_client import AgentausClient, AgentausError
from foi_redact.config import agentaus_configured
from foi_redact.decision_letter import DecisionLetterError, draft_decision_letter, find_leaked_text
from foi_redact.extract import locate, open_pdf
from foi_redact.models import (
    EXEMPTION_LABELS,
    Box,
    Decision,
    Exemption,
    Recommendation,
    Source,
    Suggestion,
)
from foi_redact.pipeline import scan_pdf
from foi_redact.release import build_release_package
from foi_redact.review import (
    context,
    manual_suggestion,
    number_suggestions,
    page_lines,
    pending_by_page,
    place_label,
    set_decisions,
)
from foi_redact.schedule import build_schedule
from foi_redact.second_opinion import SecondOpinionError, apply_narrower, get_second_opinion

PREVIEW_COLOURS = {  # RGB 0-1
    Decision.PENDING: (1.0, 0.55, 0.0),
    Decision.APPROVED: (0.0, 0.0, 0.0),
    Decision.REJECTED: (0.2, 0.6, 0.2),
}
DECISIONS = list(Decision)
OPINION_LABELS = {
    Recommendation.REDACT: "Redact as proposed",
    Recommendation.REDACT_LESS: "Redact less",
    Recommendation.RELEASE: "Release",
}

st.set_page_config(page_title="FOI Redaction Assistant", layout="wide")
state = st.session_state


# ---------- helpers ----------
def widget_key(s: Suggestion) -> str:
    return f"decision-{s.id}"


def sync_widgets(changed: list[Suggestion]) -> None:
    """After a bulk action, make each radio button show the new decision."""
    for s in changed:
        state[widget_key(s)] = s.decision.value


def invalidate_export() -> None:
    state.pop("package", None)
    state.pop("letter", None)


@st.cache_data(show_spinner=False)
def page_text(pdf: bytes, index: int) -> str:
    with open_pdf(pdf) as doc:
        return doc[index].get_text("text")


def render_page(
    pdf: bytes, index: int, numbered: list[tuple[int, Suggestion]], focus: str | None
) -> bytes:
    with open_pdf(pdf) as doc:
        page = doc[index]
        for _, s in numbered:
            for b in s.boxes:
                rect = pymupdf.Rect(b.x0, b.y0, b.x1, b.y1)
                if s.decision == Decision.APPROVED:
                    page.draw_rect(rect, color=None, fill=(0, 0, 0), fill_opacity=0.35)
                width = 3 if s.id == focus else 1.5
                page.draw_rect(rect, color=PREVIEW_COLOURS[s.decision], width=width)

        # Number labels: collision-aware, so each sits next to its own box without
        # covering any text. Preview only; the exported PDF is untouched.
        words = page.get_text("words")
        obstacles = [Box(x0=w[0], y0=w[1], x1=w[2], y1=w[3]) for w in words]
        obstacles.extend(b for _, s in numbered for b in s.boxes)
        label_h = 8
        entries = [(n, s, b) for n, s in numbered for b in s.boxes]
        entries.sort(key=lambda t: ((t[2].y0 + t[2].y1) / 2, t[2].x0))  # reading order
        for n, s, b in entries:
            label_w = 8 + 4 * len(str(n))
            label_box = place_label(b, (label_w, label_h), obstacles)
            obstacles.append(label_box)  # later labels avoid this one
            label_rect = pymupdf.Rect(label_box.x0, label_box.y0, label_box.x1, label_box.y1)
            page.draw_rect(label_rect, color=None, fill=PREVIEW_COLOURS[s.decision])
            page.insert_text(
                pymupdf.Point(label_rect.x0 + 2, label_rect.y1 - 1.5),
                str(n),
                fontsize=7,
                color=(1, 1, 1),
                fontname="helv",
            )
        return page.get_pixmap(dpi=110).tobytes("png")


# ---------- sidebar: upload, scan, progress ----------
with st.sidebar:
    st.header("Document")
    upload = st.file_uploader("PDF to review", type=["pdf"])
    can_use_agentaus = agentaus_configured()
    use_agentaus = st.toggle(
        "Use Agentaus for contextual detection",
        value=can_use_agentaus,
        disabled=not can_use_agentaus,
        help="Runs on Australian infrastructure."
        if can_use_agentaus
        else "Add AGENTAUS_API_KEY to .env to enable.",
    )
    scan_clicked = st.button("Scan", type="primary", disabled=upload is None, width="stretch")

if upload is not None and state.get("file_name") != upload.name:
    state.clear()  # new file: forget the previous document entirely
    state.file_name = upload.name

if scan_clicked and upload is not None:
    data = upload.getvalue()
    with st.spinner("Scanning each page…"):
        if use_agentaus:
            with AgentausClient() as client:
                result = scan_pdf(data, client)
        else:
            result = scan_pdf(data)
    for key in [k for k in state if str(k).startswith("decision-")]:
        del state[key]
    state.pdf = data
    state.page_count = result.page_count
    state.suggestions = result.suggestions
    state.warnings = result.warnings
    state.unchecked = result.unchecked_pages
    state.used_agentaus = use_agentaus
    invalidate_export()

st.title("FOI Redaction Assistant")
st.caption("Suggestions only. An FOI officer decides every redaction before release.")

if "suggestions" not in state:
    st.info("Upload a PDF in the sidebar and press **Scan**. Try the files in `samples/`.")
    st.stop()

suggestions: list[Suggestion] = state.suggestions

# Read radio-button choices first, so progress and the preview reflect the latest click.
focus = None
for s in suggestions:
    chosen = state.get(widget_key(s))
    if chosen is not None and chosen != s.decision.value:
        s.decision = Decision(chosen)
        focus = s.id
        invalidate_export()

if not state.used_agentaus:
    st.warning("Scanned with rules only. Names, health details and legal advice need Agentaus.")
for w in state.warnings:
    st.warning(w)

pending = pending_by_page(suggestions, state.page_count)
with st.sidebar:
    st.header("Progress")
    total_pending = sum(pending)
    decided = len(suggestions) - total_pending
    st.progress(decided / len(suggestions) if suggestions else 1.0)
    st.write(f"{decided} of {len(suggestions)} decided")
    for i, n in enumerate(pending):
        st.write(f"Page {i + 1}: " + (f"{n} to review" if n else "done"))


# ---------- page view ----------
page_index = st.number_input("Page", min_value=1, max_value=state.page_count, value=1, step=1) - 1
on_page = [s for s in suggestions if s.page == page_index]
numbered = number_suggestions(on_page)  # before the Show filter: numbers must not change
text = page_text(state.pdf, page_index)

left, right = st.columns([3, 2], gap="large")

with right:
    st.subheader(f"Page {page_index + 1}: {len(on_page)} suggestion(s)")
    show = st.radio(
        "Show", ["All", "Pending", "Approved", "Rejected"], horizontal=True, key="filter"
    )
    visible = [(n, s) for n, s in numbered if show == "All" or s.decision.value == show.lower()]

    c1, c2, c3 = st.columns(3)
    if c1.button("Approve all pending", width="stretch", disabled=not pending[page_index]):
        sync_widgets(set_decisions(suggestions, Decision.APPROVED, page=page_index))
        invalidate_export()
        st.rerun()
    if c2.button("Reject all pending", width="stretch", disabled=not pending[page_index]):
        sync_widgets(set_decisions(suggestions, Decision.REJECTED, page=page_index))
        invalidate_export()
        st.rerun()
    if c3.button(
        "Approve rule hits ≥ 90%",
        width="stretch",
        help="Check-digit-verified identifiers and the like, on this page.",
        disabled=not pending[page_index],
    ):
        changed = set_decisions(
            suggestions,
            Decision.APPROVED,
            page=page_index,
            source=Source.RULE,
            min_confidence=0.9,
        )
        sync_widgets(changed)
        invalidate_export()
        st.rerun()

    for n, s in visible:
        with st.container(border=True):
            st.markdown(f"**#{n}** {context(text, s.text)}")
            st.caption(
                f"{s.exemption.value} · {EXEMPTION_LABELS[s.exemption]} · {s.category.value} · "
                f"{s.source.value} · {s.confidence:.0%}"
            )
            st.write(s.reason)
            state.setdefault(widget_key(s), s.decision.value)
            st.radio(
                "Decision",
                [d.value for d in DECISIONS],
                key=widget_key(s),
                horizontal=True,
                label_visibility="collapsed",
            )
            if s.second_opinion is None:
                if st.button(
                    "Second opinion",
                    key=f"second-opinion-{s.id}",
                    disabled=not can_use_agentaus,
                    help="Agentaus argues both sides of this redaction. Advice only: you decide.",
                ):
                    with st.spinner("Asking Agentaus…"):
                        try:
                            with AgentausClient() as client:
                                s.second_opinion = get_second_opinion(
                                    client, s, page_text(state.pdf, s.page), suggestions
                                )
                        except (AgentausError, SecondOpinionError) as exc:
                            st.error(f"Second opinion unavailable: {exc}")
                        else:
                            st.rerun()
            else:
                opinion = s.second_opinion
                with st.expander(
                    f"Second opinion (Agentaus): {OPINION_LABELS[opinion.recommendation]}",
                    expanded=True,
                ):
                    st.markdown(opinion.summary)
                    st.markdown(f"**Case for redacting:** {opinion.case_for_redacting}")
                    st.markdown(f"**Case for releasing:** {opinion.case_for_releasing}")
                    if opinion.public_interest:
                        st.markdown(
                            f"**Public interest test (s11A(5)):** {opinion.public_interest}"
                        )
                    if opinion.narrower_text:
                        if st.button(f'Narrow to "{opinion.narrower_text}"', key=f"narrow-{s.id}"):
                            with open_pdf(state.pdf) as doc:
                                narrowed = apply_narrower(s, doc[s.page])
                            if narrowed:
                                invalidate_export()
                                st.rerun()
                            else:
                                st.error("Could not apply the narrower text on this page.")

    # ---- manual redactions ----
    with st.expander("Add a redaction the scan missed"):
        exemption = st.selectbox(
            "Exemption",
            list(Exemption),
            index=list(Exemption).index(Exemption.S47F),  # the most common; s33 is rare
            format_func=lambda e: f"{e.value} · {EXEMPTION_LABELS[e]}",
            key="manual-exemption",
        )
        reason = st.text_input("Reason", key="manual-reason")

        mode = st.radio("Select by", ["Exact text", "Whole lines"], horizontal=True)
        if mode == "Exact text":
            manual_text = st.text_input("Text exactly as it appears on this page")
            if st.button("Add text redaction") and manual_text.strip():
                with open_pdf(state.pdf) as doc:
                    boxes = locate(doc[page_index], manual_text)
                if boxes:
                    suggestions.append(
                        manual_suggestion(page_index, manual_text, boxes, exemption, reason)
                    )
                    invalidate_export()
                    st.rerun()
                st.error("Not found on this page. Copy the text exactly from the document.")
        else:
            with open_pdf(state.pdf) as doc:
                lines = page_lines(doc, page_index)
            picked = st.multiselect(
                "Lines to redact",
                range(len(lines)),
                format_func=lambda i: lines[i].text[:90],
            )
            if st.button("Add line redactions", disabled=not picked):
                for i in picked:
                    suggestions.append(
                        manual_suggestion(
                            page_index, lines[i].text, [lines[i].box], exemption, reason
                        )
                    )
                invalidate_export()
                st.rerun()

with left:
    st.image(render_page(state.pdf, page_index, numbered, focus), width="stretch")
    st.caption("Orange: pending · Shaded black: approved · Green: rejected")


# ---------- export ----------
st.divider()
st.subheader("Release package")
total_pending = sum(pending_by_page(suggestions, state.page_count))
if total_pending:
    st.info(f"{total_pending} suggestion(s) still need a decision before export.")
    st.stop()

label = st.checkbox("Show the exemption on each redaction box (e.g. s47F)", value=True)
if st.button("Prepare release package", type="primary"):
    with st.spinner("Redacting and checking…"):
        state.package = build_release_package(
            state.file_name,
            state.pdf,
            state.page_count,
            suggestions,
            label=label,
            unchecked_pages=state.unchecked,
        )

package = state.get("package")
if package is not None:
    if package.safe_to_release:
        st.success("Checked: none of the approved text can be extracted from the redacted PDF.")
    else:
        st.error(
            "Do not release. This approved text can still be extracted: "
            + ", ".join(f"page {s.page + 1}: {s.text!r}" for s in package.leaks)
        )
    manually_checked = True
    if package.unchecked_pages:
        pages = ", ".join(
            f"page {i + 1} ({why})" for i, why in sorted(package.unchecked_pages.items())
        )
        st.error(f"The tool could not fully check: {pages}. Review these pages by hand.")
        manually_checked = st.checkbox(
            "I have reviewed these pages manually and added any redactions they need."
        )
    stem = state.file_name.rsplit(".", 1)[0]
    d1, d2, d3 = st.columns(3)
    d1.download_button(
        "Redacted PDF",
        package.redacted_pdf,
        file_name=f"{stem}_redacted.pdf",
        mime="application/pdf",
        disabled=not (package.safe_to_release and manually_checked),
        width="stretch",
    )
    d2.download_button(
        "Schedule of documents (CSV)",
        package.schedule_csv,
        file_name=f"{stem}_schedule.csv",
        mime="text/csv",
        width="stretch",
    )
    d3.download_button(
        "Decision log (INTERNAL, CSV)",
        package.decision_log_csv,
        file_name=f"{stem}_decision_log_INTERNAL.csv",
        mime="text/csv",
        help="Contains the redacted text. Keep on file; never release.",
        width="stretch",
    )


# ---------- decision letter (Agentaus) ----------
if package is not None:
    st.divider()
    st.subheader("Decision letter")
    st.caption(
        "Agentaus drafts the letter to the applicant from the schedule only. "
        "It never sees the redacted text. Edit and check the draft before it is signed."
    )
    ready = package.safe_to_release and manually_checked
    if not agentaus_configured():
        st.info("Add AGENTAUS_API_KEY to .env to draft the decision letter with Agentaus.")
    elif not ready:
        st.info("Resolve the checks above before drafting the decision letter.")
    else:
        reference = st.text_input("Request reference (optional)", placeholder="e.g. FOI 26/123")
        if st.button("Draft decision letter with Agentaus"):
            rows = build_schedule(state.file_name, state.page_count, suggestions, state.unchecked)
            with st.spinner("Agentaus is drafting the letter…"):
                try:
                    with AgentausClient() as client:
                        state.letter = draft_decision_letter(
                            client,
                            state.file_name,
                            rows,
                            suggestions,
                            manually_reviewed=manually_checked,
                            reference=reference,
                        )
                except (AgentausError, DecisionLetterError) as exc:
                    st.error(f"Could not draft the letter: {exc}")
        if state.get("letter"):
            edited = st.text_area("Draft letter (edit before sending)", state.letter, height=400)
            leaked = find_leaked_text(edited, suggestions)
            if leaked:
                st.error("The edited letter contains redacted text. Remove it before downloading.")
            st.download_button(
                "Download decision letter (TXT)",
                edited,
                file_name=f"{stem}_decision_letter_DRAFT.txt",
                mime="text/plain",
                disabled=bool(leaked),
            )
