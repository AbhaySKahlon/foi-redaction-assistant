# FOI Redaction Assistant

![CI](https://github.com/AbhaySKahlon/foi-redaction-assistant/actions/workflows/ci.yml/badge.svg)

A sovereign FOI redaction assistant built on [Agentaus](https://agentaus.com.au), Trellis Data's
Australian-hosted AI model.

It reads documents being released under the *Freedom of Information Act 1982* (Cth), suggests
redactions with the exemption that applies and a reason, and lets an FOI officer approve or reject
each one. It then exports a PDF with the text **actually removed** and a draft schedule of
documents.

> The tool only suggests. A person approves every redaction before anything is released.

## How it works

```
PDF ─► extract text (local) ─┬─► rule detector (TFN, Medicare, ABN, phone, email)
                             └─► Agentaus detector (names, health, legal advice…)
                                        │
          merge + locate ◄──────────────┘
                │
          name follow-up (later surname mentions)
                │
          officer review ◄──► Agentaus second opinion (on request)
                │  every item decided?
          release package: redact, wipe metadata, schedule, decision log
                │  leak check passes? unchecked pages reviewed?
          download
```

- **Two detectors.** Rules catch fixed-format identifiers and check their check digits. Agentaus
  handles the judgement calls and suggests an exemption with a reason.
- **Names are followed up.** When a person's name is flagged, every later mention of their
  surname is suggested too, so "Ms Ramanathan" isn't missed after "Ms Priya Ramanathan".
- **Pronouns are not names.** Pronouns (he, she, they, her and so on) and ordinary words are
  never flagged, and never treated as surnames by the name follow-up.
- **Model output is checked.** Replies must match a schema, and any "finding" whose text isn't
  actually on the page is dropped.
- **Second opinion on demand.** For any suggestion, ask Agentaus to argue both sides of the
  redaction: a recommendation, the case for redacting and for releasing, and the public interest
  test for conditional exemptions. It takes the other proposed redactions on the same page into
  account, so it judges what still needs protecting. Advice only; the officer still decides. If it
  suggests narrower wording, one click shrinks the redaction to that text.
- **Real redaction.** Text under each box is deleted (not just covered), and PDF metadata is wiped.
- **Data stays in Australia.** Agentaus is the only external service called. Streamlit usage
  statistics are turned off in `.streamlit/config.toml`.

## Quick start

Needs Python 3.11 or newer.

```bash
git clone https://github.com/AbhaySKahlon/foi-redaction-assistant.git
cd foi-redaction-assistant
python -m venv .venv                 # macOS/Linux: python3 -m venv .venv
.venv\Scripts\activate               # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"

copy .env.example .env               # macOS/Linux: cp .env.example .env
# then paste your Agentaus key after AGENTAUS_API_KEY= in .env
python scripts/check_agentaus.py     # confirms the key works
streamlit run app/streamlit_app.py
```

On Windows, if `activate` is blocked, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.
With no key in `.env`, the app still runs using the rule detector only.
The sample PDFs are already in `samples/`; `python scripts/make_samples.py` rebuilds them.

## Checks

```bash
pytest            # tests never call the real API
ruff check .      # lint
ruff format --check .   # formatting
```

GitHub Actions runs all three on every push and pull request. For a full step-by-step test of
the app, including what to expect at each step, see [TESTING.md](TESTING.md).

## Project layout

| Path | What it does |
| --- | --- |
| `src/foi_redact/agentaus_client.py` | Agentaus API client: headers, retries, reply parsing |
| `src/foi_redact/detectors/rules.py` | Australian identifier rules with check-digit validation |
| `src/foi_redact/detectors/agentaus.py` | Prompt, JSON parsing and validation of model findings |
| `src/foi_redact/pipeline.py` | Scans a PDF page by page and locates findings |
| `src/foi_redact/merge.py` | Removes duplicate and overlapping findings |
| `src/foi_redact/names.py` | Safety net: finds later mentions of a flagged name (e.g. "Ms Ramanathan") |
| `src/foi_redact/review.py` | Bulk decisions, context snippets, progress, manual and whole-line redactions |
| `src/foi_redact/second_opinion.py` | Second opinion: Agentaus argues both sides of a proposed redaction |
| `src/foi_redact/redact.py` | Applies approved redactions, wipes metadata |
| `src/foi_redact/schedule.py` | Builds the schedule of documents |
| `src/foi_redact/release.py` | Release package: redacted PDF, schedule, internal decision log, leak check |
| `src/foi_redact/decision_letter.py` | Agentaus drafts the decision letter from the schedule (never the redacted text) |
| `app/streamlit_app.py` | Review screen (thin layer over the package) |
| `scripts/` | Sample generator and API key check |
| `samples/` | Synthetic FOI-style PDFs (all details invented) |
| `tests/` | Unit tests, plus an end-to-end run with a fake Agentaus |

## The review screen

- **Sidebar:** upload, scan (with or without Agentaus), and progress per page.
- **Page view:** pending boxes in orange, approved shaded black, rejected in green.
- **Each suggestion** shows the text in context, its exemption, source and confidence, and a
  pending / approved / rejected choice.
- **Second opinion:** a button on each suggestion asks Agentaus to argue both sides; one click
  applies a narrower redaction if it suggests one.
- **Bulk actions:** approve or reject everything pending on the page, or approve only
  rule hits at 90%+ confidence (check-digit-verified identifiers).
- **Missed something?** Add a redaction by exact text, or pick whole lines.
- **Release package** (only once every suggestion is decided): the redacted PDF, the schedule
  of documents, and an INTERNAL decision log. Before offering the PDF, the app re-reads it and
  blocks the download if any approved text can still be extracted.
- **Decision letter:** once the package passes its checks, Agentaus drafts the letter to the
  applicant (decision, exemptions with reasons, review rights under s54B and s54S). It is sent
  only the schedule, never the redacted text, and any draft that contains redacted text is
  discarded. The officer edits the draft on screen and downloads it.
- **Pages the tool couldn't read** (such as scans) are marked "MANUAL REVIEW REQUIRED" in the
  schedule, and the PDF download stays blocked until the officer confirms they checked them by
  hand.
- Each suggestion is numbered on the page preview and on its card, so you can match them at a glance.  

## Known issue: PyMuPDF version

PyMuPDF is pinned below 2.0. In 2.2, text after a redaction box is shifted left and partly
hidden under the box, even though it is still in the file.
`test_text_after_a_redaction_stays_where_it_was` fails if this comes back, so check it before
raising the pin.

## Rules for this repo

- **Never commit the API key.** It lives in `.env`, which is git-ignored.
- **Never add real documents.** Use or extend `scripts/make_samples.py`.
- **Keep logic out of the UI.** New behaviour goes in `src/foi_redact/` with a test; the Streamlit
  file only displays and collects decisions.
- Work on a branch, open a pull request, and let CI pass before merging.

## Team

- **Abhay Singh Kahlon**: core pipeline (detection, merge, redaction, release checks), review UI, second opinion, CI, docs.
- **Shafaat Hussain Mohammed**: decision letter drafting (`decision_letter.py`) and its tests.

## How this was built

Developed with AI coding assistants: Claude, and Agentaus through Trellis Data's Claude Code
bridge. We designed the features, reviewed every change, tested with the real Agentaus API, and
fixed the issues that testing found. While setting up the bridge we found and fixed a Windows
start-up bug: [pull request #75](https://github.com/chengyu2/agentaus_connector_for_claude_code/pull/75).

## Roadmap

- [ ] Measure and tune the Agentaus prompt on a labelled synthetic test set
- [ ] Several documents in one request, with one combined schedule
- [ ] Word documents, and scanned PDFs with locally run OCR
- [ ] Accuracy evaluation on a labelled synthetic set (items caught and missed)
- [ ] Same person redacted consistently across a batch of documents
- [ ] Draw-a-box redaction for images and signatures
