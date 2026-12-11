# BillWakeel

An agentic web platform that checks Pakistani utility bills against official tariffs and drafts a cited dispute letter you can review and send yourself.

Course project for **EC-360 Software Engineering (CEP)**, NUST CEME, Fall 2026. Instructor: Dr. Farooque Azam.

> **Disclaimer:** BillWakeel is not legal advice. It points out where a bill differs from published tariff clauses. You review every letter before sending it.

## What it does

1. **Upload** a utility bill (photo or PDF).
2. **Extraction Agent** reads it into structured data. You can correct any field.
3. **Tariff-Grounding Agent** recalculates the bill in code from NEPRA/OGRA tariff data and retrieves the exact clause for any difference.
4. **Anomaly Agent** compares against your bill history.
5. **Dispute-Letter Agent** drafts a letter that cites only verified findings, in a tone you choose (Polite, Firm, "No More Mr. Nice Guy").

Design rules: arithmetic is done in deterministic Python, never by the LLM; a finding without a verifiable cited clause is dropped; letters are never auto-submitted.

**Scope:** electricity for K-Electric, IESCO and LESCO. Gas, water and the other distribution companies were dropped from scope on 2026-12-11: such a bill is read but not checked, and the app says so.

## Tech stack

- Backend: FastAPI (Python)
- Frontend: React with Vite
- AI: Google Gemini via LangChain (`langchain-google-genai`)
- Storage: SQLite with SQLAlchemy, vector store for tariff clauses

## Repository layout
backend/
  agents/
  api/
  services/
  models/
frontend/
data/
  tariffs/
  samples/
tests/
  unit/
  integration/
  prompt/
  eval/
docs/
prompts/

## Getting started

Prerequisites: Python 3.11+, Node 18+, a Google AI (Gemini) API key.

```bash
git clone https://github.com/HopzAlot/BillWakeel.git
cd BillWakeel
cp .env.example .env        # then add your GOOGLE_API_KEY
```

**Backend**
```bash
cd backend
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload   # adjust the module path to match the code
```
Health check: http://localhost:8000/health

**Frontend**
```bash
cd frontend
npm install
npm run dev
```
App: http://localhost:5173

## API endpoints

Interactive docs (Swagger UI): http://localhost:8000/docs

Every `/bills` and `/history` call is scoped to a **session**: the frontend
keeps a random UUID in `localStorage` and sends it as the `X-Session-Id`
header (no accounts, no passwords). A `bill_id` that is not in the caller's
session is a `404`, so one browser never sees another's bills.

| Method | Path | Purpose | Success | Errors |
|---|---|---|---|---|
| `GET` | `/health` | Liveness check | `200` | — |
| `POST` | `/bills` | Upload a bill (multipart `file`) into the caller's session | `201` | `415` bad type, `413` too large, `400` empty |
| `POST` | `/bills/{bill_id}/extract` | Run Extraction Agent | `200` | `404`, `502`, `422` |
| `PUT` | `/bills/{bill_id}/extraction` | Save corrected values | `200` | `404`, `422` |
| `GET` | `/bills/{bill_id}/findings` | Recalculate and return cited findings (saved with the bill) | `200` | `404`, `422` |
| `POST` | `/bills/{bill_id}/analyse` | Run extraction (if missing), tariff check, citation check and anomaly check in one call; returns each step's state | `200` | `404`, `409` already running, `429`/`502`/`422` extraction failed |
| `DELETE` | `/history/{bill_id}` | Delete one bill, its findings and any stored image | `200` | `404`, `400` no session |
| `DELETE` | `/history` | Delete everything saved for this session | `200` | `400` no session |
| `GET` | `/history` | The session's bills, newest first (`?utility=` to filter) | `200` | — |
| `GET` | `/history/{bill_id}` | One bill's saved extraction, findings and warnings | `200` | `404` not in session or not extracted |
| `GET` | `/complaint-destinations/{provider}` | Verified complaint contact for a provider (full company name OK); K-Electric, IESCO, LESCO, SNGPL, SSGC | `200` | `404` unknown provider or none verified yet |

**Complaint destinations (SCRUM-40)** come from `data/routing/complaint_destinations.json`.
Only rows recorded against a provider's official page, with a `source_url` and a
`verified_on` date, are served. Fields the official page does not show (for
example LESCO's email and phone) are left empty and the UI hides them. A
provider with no verified row returns `404`. Nothing is sent by the app — the UI
offers copy, print-to-PDF and `mailto` only.

**Example `curl` commands:**

```bash
# Health check
curl http://localhost:8000/health

# Upload a bill (jpg, png, or pdf)
curl -X POST http://localhost:8000/bills \
  -F "file=@bill.jpg"

# Run extraction on an uploaded bill
curl -X POST http://localhost:8000/bills/<bill_id>/extract

# Save corrected extraction values
curl -X PUT http://localhost:8000/bills/<bill_id>/extraction \
  -H "Content-Type: application/json" \
  -d '{"utility":"electricity","provider":"K-Electric","units_consumed":310,"charges":[],"low_confidence_fields":[]}'
```


**Verify the Gemini connection**
```bash
python check_connection.py
```

## Team and roles (Sprint 1)

| Member | Sprint 1 role |
|---|---|
| Muhammad Rehan Saqib | Developer |
| Muhammad Abdullah Baig | Developer |
| Ayesha Zafar | Scrum Master |
| Muhammad Abdullah Swati (GC) | Product Owner |

Roles rotate every sprint. See `docs/` for the schedule.

## Prompts

Each agent's instructions to Gemini live as a versioned file under
`prompts/<agent>/vN.md` (e.g. `prompts/extraction/v1.md`). A released version
is never edited; a change ships as a new version file plus a row in
`prompts/CHANGELOG.md`. Full convention: [CONTRIBUTING.md](CONTRIBUTING.md#6-prompts-and-engineering-decisions).

## Project management

- Jira board: https://software-ka-project.atlassian.net/jira/software/projects/SCRUM/boards/1
- Process, branch names, commit format, PRs and Definition of Done: see [CONTRIBUTING.md](CONTRIBUTING.md)
- Plan and sprint dates: see `docs/BillWakeel_Roadmap.md`

## Sprint schedule

| Sprint | Dates |
|---|---|
| 1 | 12 Oct – 23 Oct 2026 |
| 2 | 26 Oct – 6 Nov 2026 |
| 3 | 9 Nov – 20 Nov 2026 |
| 4 | 23 Nov – 4 Dec 2026 |

**Backend setup (Windows PowerShell)**

Prerequisites: Python 3.11+ and a Google Gemini API key for AI functionality.

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Configure the project-root `.env` file with the following settings:

```dotenv
GOOGLE_API_KEY=your_google_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_RPM=15
FRONTEND_ORIGIN=http://localhost:5173
MAX_UPLOAD_MB=10
UPLOAD_DIR=data/uploads
# Uploaded images are deleted once the bill has been read. Set KEEP_UPLOADS=1 to keep them
# (development and evaluation only). Images never read are removed after this many minutes.
# KEEP_UPLOADS=0
UPLOAD_RETENTION_MINUTES=120
# Free-tier guards (0 turns one off), and where the history file lives. See docs/deployment.md.
GEMINI_RPD=450
SESSION_READS_PER_HOUR=20
GEMINI_TIMEOUT_SECONDS=45
# DATABASE_PATH=data/billwakeel.db
```

Start the development server from the `backend/` directory:

```powershell
uvicorn main:app --reload
```

Health check: http://127.0.0.1:8000/health

API documentation: http://127.0.0.1:8000/docs

Run backend tests:

```powershell
python -m pytest -q
```

Do not commit `.env` or any real API keys.

## Evaluation

`python tests/eval/run_full_eval.py` runs the golden and seeded sets and writes the metrics to `docs/eval/`
(add `--extract` to read the 15 sample images with the real model). See `docs/decisions.md` for what the numbers mean.
