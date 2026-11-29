# Testing guide

How to check that the FOI Redaction Assistant works, from automated tests to a full manual run.
Commands are for **Windows** (PowerShell or the VS Code terminal). Mac/Linux versions are noted
where they differ.

Work through the parts in order the first time. After that, run Part 2 before every push.

---

## Part 1: Set up (once per machine)

```bash
python --version                  # must be 3.11 or newer
python -m venv .venv
.venv\Scripts\activate            # Mac/Linux: source .venv/bin/activate
pip install -e ".[dev]"
copy .env.example .env            # Mac/Linux: cp .env.example .env
python scripts/make_samples.py    # builds the three sample PDFs in samples/
```

Open `.env` and paste your key after `AGENTAUS_API_KEY=` (no quotes, no spaces).

You know the virtual environment is active when your prompt starts with `(.venv)`. Activate it
again every time you open a new terminal.

---

## Part 2: Automated checks (before every push)

```bash
pytest                 # all tests, about 1 second
ruff check .           # code problems
ruff format --check .  # formatting
```

**Expected:** `34 passed`, `All checks passed!`, and `files already formatted`.

The tests never call the real Agentaus API (they use a fake one), so they work without a key
and in GitHub Actions.

Useful variations:

```bash
pytest -v                              # list every test by name
pytest tests/test_rules.py             # one file
pytest -k redaction                    # tests whose name contains "redaction"
pytest -x                              # stop at the first failure
ruff check . --fix                     # fix what ruff can fix automatically
ruff format .                          # reformat the code
```

What the test files cover:

| File | Covers |
| --- | --- |
| `test_rules.py` | Check digits (TFN, ABN, Medicare) and phone/email patterns |
| `test_agentaus.py` | The API request format, retries, and parsing of model replies |
| `test_pipeline_and_redact.py` | Scanning, real text removal, word positions after redaction, metadata wiping |
| `test_review_and_release.py` | Bulk decisions, manual redactions, leak check, unreadable pages |
| `test_names.py` | Finding later mentions of a flagged name ("Ms Ramanathan") |
| `test_end_to_end.py` | The whole flow on the sample briefing note with a fake Agentaus |

---

## Part 3: Check the Agentaus connection

```bash
python scripts/check_agentaus.py
```

**Expected:** a "Raw reply" containing JSON, then `Parsed N valid finding(s)` with items such as
the stress-leave detail (s47F) and the legal advice (s42).

| You see | Meaning | Fix |
| --- | --- | --- |
| `AGENTAUS_API_KEY is not set` | `.env` is missing or empty | Check `.env` exists in the project folder and has the key |
| `HTTP 401` or `HTTP 403` | Key rejected | Re-copy the key with no spaces; check it with Cheng |
| `HTTP 406` | Wrong `Accept` header | Shouldn't happen; tell Abhay |
| `failed after retries (ReadTimeout…)` | Agentaus slow or unreachable | Try again; check your internet connection |
| A reply but `Parsed 0 valid finding(s)` | Reply isn't in the JSON shape we asked for | Save the raw reply; the prompt in `detectors/agentaus.py` needs tuning |

**Write down the raw reply the first time.** It is the best evidence of how Agentaus behaves.

---

## Part 4: Manual test of the app

```bash
streamlit run app/streamlit_app.py
```

The app opens at http://localhost:8501. Stop it with **Ctrl+C** in the terminal.

Tick each row as you go. If a result differs, note what you saw.

### 4a. Rules only (no Agentaus)

Turn **off** "Use Agentaus" in the sidebar.

| # | Do | Expected |
| --- | --- | --- |
| 1 | Upload `samples/briefing_note.pdf`, press **Scan** | Warning: "Scanned with rules only…". 6 suggestions in total |
| 2 | Look at page 1 | TFN `123 456 782`, Medicare `2123 45670 1`, the email, mobile `0412 345 678`, office line `(02) 6123 4567`, all in orange boxes |
| 3 | Go to page 2 | ABN `51 824 753 556` at 40% confidence (company ABNs are usually public) |

### 4b. With Agentaus

Turn **on** "Use Agentaus" and press **Scan** again.

| # | Do | Expected |
| --- | --- | --- |
| 4 | Scan | More suggestions than in 4a, marked `agentaus` |
| 5 | Check page 1 | Should flag the complainant's name and "stress leave" (health, s47F). Should **not** flag Daniel Okafor (an official doing his job). The later "Ms **Ramanathan** lodged a complaint" must be flagged too, by Agentaus or as `name_follow_up` |
| 6 | Check page 2 | Should flag the legal advice (s42), the supplier's unit price (s47G) and the "draft view" sentence (s47C) |

Agentaus results can vary between runs. Record what it found and missed for each sample: that's
the evidence you'll use to tune the prompt and to present accuracy.

### 4c. Reviewing

| # | Do | Expected |
| --- | --- | --- |
| 7 | Page 1: **Approve rule hits ≥ 90%** | TFN, Medicare, email and mobile change to approved (shaded black) |
| 8 | Set the office line `(02) 6123 4567` to **rejected** | Its box turns green; the sidebar count drops by one straight away |
| 9 | Use the **Show** filter: Pending / Approved / Rejected | The list changes to match |
| 10 | **Approve all pending** | Sidebar shows "Page 1: done" |
| 11 | Open **Add a redaction the scan missed**, choose **Whole lines**, pick the "To brief the Minister…" line, **Add line redactions** | New approved suggestion marked `manual`, exemption s47F |
| 12 | Try **Exact text** with `Northgate` | Added and approved |
| 13 | Try **Exact text** with `not in this document` | Error: "Not found on this page…" |
| 14 | Page 2: reject the unit price, approve the rest | Sidebar shows both pages done |

### 4d. Exporting

| # | Do | Expected |
| --- | --- | --- |
| 15 | Before every item is decided | "N suggestion(s) still need a decision before export." No export button |
| 16 | Once all are decided: **Prepare release package** | Green "Checked: none of the approved text can be extracted…" and 3 download buttons |
| 17 | Change any decision | The release package disappears (it was out of date); prepare it again |
| 18 | Download all three files | `…_redacted.pdf`, `…_schedule.csv`, `…_decision_log_INTERNAL.csv` |

### 4e. Inspect the redacted PDF yourself

Open `briefing_note_redacted.pdf` in a normal PDF reader:

| # | Check | Expected |
| --- | --- | --- |
| 19 | **Ctrl+F** for `0412`, `Ramanathan`, `stress` | Not found |
| 20 | Select all text (**Ctrl+A**), copy, paste into Notepad | No redacted text appears |
| 21 | Words right next to black boxes ("lodged", "were", "or at") | Fully visible, not cut off |
| 22 | Rejected items (office line, unit price) | Still visible |
| 23 | File → Properties | Author and title are empty |
| 24 | Each black box | Shows its exemption, e.g. `s47F` |

Open the schedule CSV: one row per page, "Release in part" with the exemptions used. The decision
log lists every suggestion, including rejected ones, **with the redacted text**. That's why
it's marked INTERNAL and must never be released.

### 4f. Edge cases

| # | Do | Expected |
| --- | --- | --- |
| 25 | Upload `samples/scanned_letter.pdf` and scan | Warning: "Page 1 has no text layer (scanned?)". 0 suggestions |
| 26 | Prepare its release package | Red error: the page couldn't be checked. **PDF download is disabled** until you tick "I have reviewed these pages manually…". Schedule says `MANUAL REVIEW REQUIRED` |
| 27 | Upload `samples/email_chain.pdf` (rules only) | 1 suggestion: `0498 765 432` |
| 28 | Reject everything and export | Schedule says "Release in full" |
| 29 | Put a wrong key in `.env`, restart the app, scan with Agentaus | A warning per page: "Agentaus failed on page N: … HTTP 401". Rule results still appear; those pages are marked for manual review at export |
| 30 | Upload a different PDF | The previous document's suggestions are cleared |

---

## Part 5: Before you push to GitHub

```bash
pytest
ruff check .
ruff format --check .
git status                  # .env must NOT be listed
git check-ignore -v .env    # should print the .gitignore line that hides it
```

If `.env` ever appears in `git status`, stop and don't commit. Ask Abhay.

---

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `'python' is not recognized` | Install Python 3.11+ from python.org and tick "Add to PATH"; or try `py` instead of `python` |
| `activate` blocked ("running scripts is disabled") | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then activate again |
| `ModuleNotFoundError: foi_redact` | Activate `.venv`, then run `pip install -e ".[dev]"` again |
| `streamlit: command not found` | The venv isn't active; or use `python -m streamlit run app/streamlit_app.py` |
| Port 8501 already in use | `streamlit run app/streamlit_app.py --server.port 8502` |
| VS Code shows import errors | Ctrl+Shift+P → **Python: Select Interpreter** → pick the one in `.venv` |
| Words next to redactions look cut off | Check `pip show pymupdf` reports 1.26.x. Version 2.x has a known bug (see README) |
| Samples missing | `python scripts/make_samples.py` |
| Changed `.env` but nothing changed | Stop the app (Ctrl+C) and start it again; settings load at start-up |
