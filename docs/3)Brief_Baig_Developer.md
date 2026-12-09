# BillWakeel: Team Member Brief (Baig, Developer)

*Sprint 3: Sat 5 to Tue 8 December 2026. Read with `CONTRIBUTING.md` and `docs/BillWakeel_DoR_DoD_Roles.md`.*

## How to use this file
    
This file is a complete brief for one team member, written so that you (or an LLM assistant you give it to) can understand the project and start work.

**If you use an LLM:** give it this file, `CONTRIBUTING.md` and `docs/BillWakeel_DoR_DoD_Roles.md`, then say: *"Read all three. I am the person described in Part B. Read the code in the repo before writing anything, then help me complete my first story step by step, following the repo rules."* Review and run everything it writes. You must be able to explain every line in the viva.

**Rules any assistant must follow:**
1. No API keys or real personal bill data in code, commits or chats. Use `.env` and the anonymised samples.
2. The LLM never does bill arithmetic. Money maths stays in plain Python.
3. Never invent tariff rates, clauses, email addresses, phone numbers or office addresses. If you cannot find an official source, leave it empty and say so.
4. Every commit: `SCRUM-<n> #comment short description`, on one line.
5. Do not change a shared contract (Part A, section 6) without telling the group and its owner first.
6. Take expected values in tests from a real bill or an official document, never from our own engine's output.
7. Build only your own tickets. Ask before pulling work forward from another ticket or sprint.
8. Do not say something works until you have run it.
9. Before coding, list the edge cases (section 9), handle them, test them, and tell the owner of any case outside your story.

---

# PART A: THE PROJECT (same in every brief)

## 1. The product

**BillWakeel** lets a user upload a utility bill, recalculates it from the official tariff, shows which published clause any charge differs from, flags unusual changes, and drafts a dispute letter the user reviews and sends themselves. Nothing is ever submitted automatically.

## 2. Sprint 3

**Dates:** Saturday 5 December to Tuesday 8 December 2026. Treat Monday night as the code deadline; Tuesday is integration, review and retrospective.

**Goal:** a user goes from uploading a bill to a dispute letter they can review.

| Ticket | Story | Pts | Owner |
|---|---|---|---|
| SCRUM-41 | Pipeline orchestrator for the four agents | 5 | Rehan |
| SCRUM-38 | Dispute-Letter Agent v1 (citation-bound) | 8 | Rehan |
| SCRUM-37 | Anomaly Agent v1 using bill history | 5 | Swati |
| SCRUM-51 | Capture consumer status in extraction | 3 (proposed) | Swati |
| SCRUM-44 | Guardrails and final citation verification | 5 | Ayesha |
| SCRUM-42 | Lightweight sessions and bill history view | 3 | Baig |
| SCRUM-39 | Tone picker for letters | 2 | Baig |
| SCRUM-40 | Complaint destination routing table | 3 | Baig |

**Roles:** Swati is Scrum Master, Ayesha is Product Owner, Rehan and Baig are Developers.

**This is a very tight sprint.** About 34 points in four days. If we are behind on Monday morning, we drop SCRUM-40 first, then SCRUM-39. The Product Owner makes that call.

## 3. What already works (Sprint 2, on `dev`)

| Piece | Where |
|---|---|
| Upload, extract, save corrections, findings endpoints | `backend/api/bills.py` (still in-memory) |
| Extraction Agent, prompt v1 | `backend/agents/extraction.py`, `prompts/extraction/v1.md` |
| Bill-to-tariff bridge | `backend/services/bill_to_tariff.py` |
| Recalculation engine | `backend/services/tariff_engine.py` |
| Clause retrieval (local embeddings) | `backend/services/tariff_retrieval.py` |
| Tariff-Grounding Agent | `backend/agents/grounding.py`, `prompts/grounding/v1.md` |
| Gemini client, retries, per-minute limit | `backend/services/gemini.py` |
| Database models and CRUD (not used by the API yet) | `backend/db.py`, `backend/models/db_models.py`, `backend/crud/` |
| Upload page, editable form, findings view | `frontend/src/` |

**Supported for findings:** electricity from K-Electric, IESCO and LESCO only. Gas and HAZECO bills extract but cannot be checked.

## 4. Known limits you must not hide

- **Household (A-1a) bills are barely checked** until SCRUM-51: energy, fixed charge, GST and duty are skipped, and the recalculated total rests on an assumed status. On `iesco_001` the estimate is about half the real bill.
- Extraction prompt v1 can pick the later late-payment total, and misreads some charge labels (on `iesco_001`, electricity duty was read as "TV FEE").
- Monthly fuel adjustment and surcharge amounts are not checked. K-Electric's duty base is unverified. No quarterly adjustment is recorded after November 2026.
- An empty findings list does **not** mean the bill is correct. Always show the response's `warnings`.

## 5. Setup (do this first)

```bash
git switch dev
git pull
.venv/bin/python -m pip install -r backend/requirements.txt   # SQLAlchemy is new
.venv/bin/python -m pytest                                    # expect 201 passed, 1 xfailed
cd backend && ../.venv/bin/uvicorn main:app --reload          # terminal 1
cd frontend && npm install && npm run dev                     # terminal 2
```

Adjust the Python path if your environment differs (Windows: `.venv\Scripts\python`). `.env` is copied from `.env.example`; set `GOOGLE_API_KEY`. The model is `gemini-3.5-flash-lite`: 15 calls a minute and 500 a day on the free tier, so mock Gemini in unit tests.

## 6. Shared contracts for this sprint (proposed: confirm on Saturday)

Existing contracts in `backend/models/bill.py` and `backend/models/finding.py` stay as they are, except the three fields in 6.1.

Rehan puts the new model files below in one small PR on Saturday so everyone can code against them. Raise objections before it merges. After that, changing a field needs the owner and the group.

### 6.1 `BillExtraction` additions (owner: Swati)
```python
consumer_status: Optional[Literal["lifeline", "protected", "unprotected"]] = None
document_incomplete: bool = False   # cropped or unreadable parts, see section 9.2
reading_type: Optional[Literal["actual", "estimated"]] = None   # used by SCRUM-37
```
`None` means the bill does not show it. Never guess.

### 6.2 Anomalies, `backend/models/anomaly.py` (owner: Swati)
```python
class AnomalyFlag(BaseModel):
    kind: Literal["consumption_spike", "amount_spike", "estimated_reading"]
    billing_month: Optional[str]
    observed: Optional[float]
    baseline: Optional[float]
    explanation: str

def detect_anomalies(current: BillExtraction, history: list[BillExtraction]) -> list[AnomalyFlag]
```

### 6.3 Guardrails, `backend/services/guardrails.py` (owner: Ayesha)
```python
def verify_findings(response: FindingsResponse, disco: str, billing_month: str | None) -> FindingsResponse
```
Returns only findings whose citation checks out. Each dropped finding adds a plain sentence to `warnings`.

### 6.4 Letters, `backend/models/letter.py` (owner: Rehan)
```python
Tone = Literal["polite", "firm", "blunt"]   # "blunt" is shown as "No More Mr. Nice Guy"

class LetterRequest(BaseModel):
    tone: Tone = "polite"

class LetterResponse(BaseModel):
    bill_id: str
    tone: Tone
    subject: str
    body: str
    cited_clause_ids: list[str]
    disclaimer: str
    prompt_version: str
    model: str
```
`POST /bills/{bill_id}/letter`. With no verified findings it returns 409 and no letter.

### 6.5 Complaint destinations, `backend/models/routing.py` (owner: Baig)
```python
class ComplaintDestination(BaseModel):
    provider: str
    office_name: str
    email: Optional[str] = None
    postal_address: Optional[str] = None
    phone: Optional[str] = None
    source_url: str       # official page the details came from
    verified_on: date
```
`GET /complaint-destinations/{provider}`; 404 when we have nothing verified.

### 6.6 History (owner: Baig)
- The frontend creates a random UUID, keeps it in `localStorage` and sends it as `X-Session-Id`. No accounts or passwords.
- `GET /history` returns `list[BillSummary]`: `bill_id, filename, provider, billing_month, units_consumed, total_payable_by_due_date, findings_count`.
- CRUD function used by the pipeline: `list_history(db, session_id, utility, exclude_bill_id) -> list[BillExtraction]`, oldest first.
- A user must never see another session's bills.

### 6.7 Pipeline (owner: Rehan)
`POST /bills/{bill_id}/analyse`, run **after** the user has saved corrections.
```python
class PipelineStep(BaseModel):
    name: Literal["extraction", "grounding", "guardrails", "anomaly"]
    status: Literal["ok", "failed", "skipped"]
    detail: Optional[str] = None

class PipelineResponse(BaseModel):
    bill_id: str
    steps: list[PipelineStep]
    extraction: BillExtraction
    findings: Optional[FindingsResponse] = None
    anomalies: list[AnomalyFlag] = []
```
Extraction runs only if the bill has none, so corrections are never overwritten.

## 7. Order of work and dependencies

| When | What must be merged |
|---|---|
| **Sat 5** | Contract PR (Rehan). Everyone branches and starts |
| **Sun 6** | SCRUM-42 history (Baig), SCRUM-51 (Swati), SCRUM-44 (Ayesha). Mid-sprint burndown screenshot |
| **Mon 7** | SCRUM-37, SCRUM-38, SCRUM-40, SCRUM-39, then SCRUM-41 last |
| **Tue 8** | Fixes only, full run on sample bills, review, burndown, retrospective |

- SCRUM-37 needs history from SCRUM-42. Until it merges, test with hand-made history lists.
- SCRUM-38 can be built on sample findings, but is not Done until it uses SCRUM-44.
- SCRUM-39 needs SCRUM-38. SCRUM-40's buttons need the letter screen.
- SCRUM-41 joins everything.

**Avoiding conflicts:** put new endpoints in your own router file (`backend/api/history.py`, `letters.py`, `routing.py`, `pipeline.py`) and add one line in `main.py`. Only Baig changes the storage code in `bills.py`; only Rehan moves the findings logic out of it. Pull `dev` into your branch at least twice a day.

## 8. Repo rules

- Branch from `dev`: `feature/SCRUM-<n>-<short-name>`. Never from `main`.
- Commit often, with the email that matches your Jira account.
- PR into `dev`, title starts with the key, merge with **Create a merge commit**, delete the branch.
- **Reviewers:** Baig reviews Rehan. Swati reviews Baig. Ayesha reviews Swati. Rehan reviews Ayesha. Review within a few hours this sprint.
- Prompts: new file in `prompts/<agent>/`, a row in `prompts/CHANGELOG.md`, never edit a released version.
- Architecture decisions go in `docs/decisions.md` in the same PR.
- Done means: merged through a reviewed PR, tests pass, acceptance criteria demonstrated, docs updated, Jira ticket Done with points.

## 9. Edge cases (mandatory for every story)

**Rule from now on:** before you write code, list what can go wrong with your story. Put that list in the PR description with, for each case, what the app does and the test that proves it. A reviewer rejects a PR without it. If you find a case that touches someone else's piece, tell the group the same day.

**The principle:** when the app cannot check something, it says so. It never guesses, never shows an error page, never says a bill is fine when it did not check it, and never raises a finding it cannot stand behind.

### 9.1 Bugs confirmed in the current code (tested 5 December)

| # | Case | What happens now | Required behaviour | Fix owner | Priority |
|---|---|---|---|---|---|
| E1 | No charge lines read (cropped or summary-only bill) | No findings and no warnings, so the screen says no discrepancies | Say the charges could not be read; do not report a check | Ayesha, Baig (screen) | 1 |
| E2 | Bill older than the tariff on file (July 2024, January 2026) | Compared with current rates, giving a false finding on fixed charges | Not checked, with a plain reason | Ayesha | 1 |
| E3 | One charge printed on two lines (two quarterly adjustments; peak and off-peak energy) | Each line is compared with the full amount, giving two false findings even when the sum is right | Add up the lines for a component, then compare once | Rehan | 1 |
| E4 | Negative units (net metering) or zero sanctioned load | Unhandled validation error, so the user gets a server error | Clear 422 message | Rehan | 1 |
| E5 | Utility read as gas but provider is an electricity company | Checked against electricity tariffs | Not checked, with a reason | Ayesha | 2 |
| E6 | Bill month after the last recorded quarterly adjustment | Only the adjustment is skipped; other charges use current rates without saying they may be out of date | Add a clear warning | Ayesha | 2 |
| E7 | K-Electric code `A1-R` | "No tariff found" | Map to the right code only when load and the official schedule support it | Rehan | 2 |
| E8 | K-Electric charge names (`Sales Tax u/s 3(1)`, `Uniform Quarterly Adjustment`) | Not recognised, so silently not checked | Recognise them (after E3), and list unrecognised lines as not checked | Rehan | 2 |
| E9 | Time-of-use household bills (`A-1b(03)T`, K-Electric peak/off-peak) | Cannot be calculated: the A-1(b) schedule needs a consumer status that is never set for this code, and peak and off-peak units are not in `BillExtraction` | Keep unsupported unless properly handled, with a message that says why | Rehan | 3 |

Priority 1 items can mislead or crash and must be fixed before the demo. Priority 3 can wait.

Missing units, load or tariff category already return a clear error. Keep it that way.

### 9.2 Cropped, partial or unreadable uploads

People will upload half a bill. Handling it is shared work:

1. **Extraction (Swati):** add `document_incomplete: bool = False` to `BillExtraction` (a contract change for section 6.1). Prompt v2 sets it when edges are cut off or a section is missing or unreadable. Missing values stay `null`; the model must never fill them in.
2. **Code check (Ayesha):** do not rely on the model alone. A bill is not checkable if provider, billing month, tariff category, load or units are missing, or no charge lines were read. If the charge lines do not add up to the printed current bill or total (allow for arrears and fuel adjustment), warn that lines may be missing.
3. **Screen (Baig):** say which parts are missing and ask for a full, flat, well-lit photo or the PDF. Let the user type missing values in the form.
4. **Pipeline and letter (Rehan):** grounding is `skipped` with the reason, and no letter is offered.

Test with `k-electric_002` (header cut off: tariff code, load, bill month and issue date not visible; the rest is readable) and with deliberately cropped copies of other samples: top cut, bottom cut, one side cut.

### 9.3 Checklist to run against every story

- **Input:** not a bill at all; two bills in one file; rotated, blurred, dark or partly covered; multi-page PDF; very large or empty file; Urdu-only fields.
- **Values:** missing, zero, negative, very large; amounts with commas or a trailing minus; credits; arrears and instalments; a bill covering more than one month.
- **Tariffs:** unsupported company; time-of-use; net metering; commercial and industrial; dates outside the tariff on file.
- **Services:** Gemini fails, times out, returns nonsense or hits the 15 calls a minute limit; database missing or from an older version.
- **Users:** clicks twice; edits after results are shown; goes back; uploads the same bill again; another session's bill id.
- **Hostile input:** text on the bill that reads like an instruction to the model; script in a charge name.

## 10. New sample bills

Five LESCO, K-Electric and IESCO bills, shared with the owners' permission. Personal details are blacked out and ground-truth JSON files are drafted. **They are pushed on `feature/SCRUM-41-sample-bills` and reach `dev` when that pull request is merged. Reviewers: check each label against its image.**

| Sample | What the app does today | Use it for |
|---|---|---|
| `iesco_003` (Oct 2026) | No findings, one status warning. Prints "Unprotected" but the app does not read it | SCRUM-51; summary lines only, nothing says the lines were not checked (E1) |
| `k-electric_001` (Jan 2026) | "No tariff found" for A-1 | Full charge lines; E2, E7, E8 |
| `k-electric_002` (Apr 2026) | Rejected: no tariff category | Cropped header: tariff code, load, bill month and issue date not visible. Readings, rates and charge lines are visible (E3, 9.2) |
| `lesco_001` (Jul 2024) | **Two false findings** (fixed charge, GST) | Commercial, older than the tariff (E2) |
| `lesco_002` (Jun 2026) | Rejected: no units | Time-of-use with net metering, two meter pairs, summary only (E4, E9) |

## 11. Privacy: what the app keeps today (known gap)

**Decided 5 December:** the core fix (not keeping uploaded images) is not part of Sprint 3. It will be done next sprint under SCRUM-48.

- Every uploaded bill image is saved unchanged in `data/uploads/` and **never deleted**. It shows name, address, account numbers and sometimes CNIC.
- The unredacted image is sent to Google's Gemini for extraction.
- `BillExtraction` has no name, address or account fields, but the free-text `notes` field has no rule against them, and the original file name is kept.
- The roadmap rule "do not retain bill images after extraction unless the user opts in, provide delete my data" belongs to SCRUM-48 (Sprint 4) and **is not built**.

Until then:
- **Baig (SCRUM-42):** store nothing personal that is not needed: no image bytes in the database, no original file name.
- **Swati (prompt v2):** tell the model never to put names, addresses, CNIC, account, reference or meter numbers in any field, including `notes`, and test it.
- **Everyone:** do not tell anyone, or write in the report, that personal details are not saved.

---

# PART B: YOUR BRIEF, MUHAMMAD ABDULLAH BAIG

**Sprint 3 role: Developer. Stories: SCRUM-42 (3), SCRUM-39 (2), SCRUM-40 (3), 8 points.**

Do SCRUM-42 first: Swati and Rehan depend on it.

## B1. SCRUM-42: Sessions and bill history (3)
Branch `feature/SCRUM-42-bill-history` from `dev`.

**Acceptance criteria:** "History persists per session or account; list view shows previous bills and findings."

1. `Bill` in `models/db_models.py` has no session or time column. Add `session_id` and `created_at`. `init_db()` in `db.py` only adds the `warnings` column to old databases, so extend it, or an existing `data/billwakeel.db` will break. Test with an old database file.
2. Replace `_bill_store` and `_extraction_store` in `api/bills.py` with the CRUD functions in `crud/`. Existing tests use those dictionaries (`test_findings_endpoint.py`, `test_upload.py`); update them, and use a temporary database in tests.
3. When findings are produced, save them with `save_findings(db, bill_id, findings, warnings)`.
4. Add `GET /history`, `GET /history/{bill_id}` and `list_history(...)` (section 6.6) in `api/history.py`.
5. Every bill endpoint checks the session: another session's `bill_id` returns 404.
6. Frontend: session id in `localStorage`, `X-Session-Id` on every request, a History page with a route in `App.jsx`, showing past bills, their findings **and warnings**.

**Tests:** data survives an app restart; two sessions cannot see each other; old database upgrades.

## B2. SCRUM-39: Tone picker (2)
Branch `feature/SCRUM-39-tone-picker`, after Rehan's letter agent merges.

**Acceptance criteria:** "Same facts in all three tones; selector in UI; prompt tests confirm facts are unchanged across tones."

1. Tones: polite, firm, blunt (label it "No More Mr. Nice Guy"). Blunt means direct and insistent, never insulting or accusing.
2. Tone instructions go in a new prompt version (`prompts/letter/v2.md`) with a changelog row. Do not change facts, amounts or citations.
3. UI: a **Draft letter** button when there are findings, a tone selector, the letter in an editable text box, the disclaimer always visible. On 409 explain that there is nothing verified to dispute, without saying the bill is correct.
4. Prompt test in `tests/prompt/`: for all three tones, the same amounts and clause ids appear and banned words do not.

## B3. SCRUM-40: Complaint destinations (3)
Branch `feature/SCRUM-40-complaint-routing`.

**Acceptance criteria:** "Table per DISCO and gas company verified against official pages; copy, PDF download and mailto actions work."

1. `data/routing/complaint_destinations.json` for K-Electric, IESCO, LESCO, SNGPL and SSGC.
2. Open each company's official page yourself. Record the page link and the date. **Never take contact details from an LLM, memory or a directory site.** If you cannot verify a field, leave it empty.
3. `GET /complaint-destinations/{provider}` in `api/routing.py`. The provider on a bill is often the full company name; reuse `normalize_disco` in `services/bill_to_tariff.py` and add the gas names.
4. Buttons: copy to clipboard, download as PDF (the browser's print-to-PDF on a print-only layout is enough), and mailto with subject and body. Long letters can exceed mailto limits, so offer copy as the fallback.
5. Show where the contact came from. Nothing is sent by the app.

## B4. Day plan
| Day | Tasks |
|---|---|
| Sat 5 | Confirm contracts. SCRUM-42 backend |
| Sun 6 | Finish and merge SCRUM-42. Collect verified contacts |
| Mon 7 | SCRUM-40, then SCRUM-39 once the letter agent is in |
| Tue 8 | Fixes, demo of history, letter and routing |

If time runs out, SCRUM-40 is dropped first, then SCRUM-39. SCRUM-42 is not droppable.

## B5. Reviews
You review **Rehan's** PRs (contracts, SCRUM-38, SCRUM-41). **Swati** reviews yours.

## B6. Pitfalls
- Do not commit `data/billwakeel.db` or anything in `data/uploads/`.
- Keep the `warnings` display and the "not legal advice" note on every results screen.
- Run `npm run build` and `npm run lint`, and click through in a browser before opening a PR.

## B7. Viva
How sessions work and what they do not protect; why SQLite; how the three tones keep the same facts; where each contact came from.

## B8. Edge cases you own
- **Screen for E1 and cropped bills (9.2 item 3):** never show "No discrepancies found" when nothing was compared.
- **History (SCRUM-42):** same bill uploaded twice; two bills for one month; bills from different houses in one session; no history yet; cleared `localStorage`; missing or malformed session header; saving fails halfway; old database file.
- **Tones (SCRUM-39):** user edits the letter then changes tone (do not silently lose edits); double clicks; rate limit reached; blunt tone must stay non-accusatory.
- **Routing (SCRUM-40):** unknown or unsupported company; full company name; no verified email (disable mailto and offer copy); letter too long for mailto; `&`, `%` and new lines in the mailto link.
