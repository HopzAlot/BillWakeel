# BillWakeel demo script

For the final presentation (SCRUM-49). About 6 minutes live, plus questions. Everything below was run end to end in a real
browser on 2026-12-11 (two rehearsals, 11 checks each, both passed: `docs/demo/record_demo.mjs`).

## Before you start (10 minutes ahead)

1. Backend and frontend running, with a Gemini key set (`GOOGLE_API_KEY`). `GET /health/ready` must say `"model_key_configured": true`.
2. Seed the demo account: `python scripts/seed_demo.py`, then in the browser console on the app:
   `localStorage.setItem("billwakeel.session", "demo-account"); location.reload()`. History now shows six months (synthetic history built
   from real IESCO bills: say so if asked).
3. Have these files ready to pick in the upload dialog (all in `data/samples/`): `iesco_002.jpg`, `lesco_001.jpg`, `sngpl_001.jpg`.
4. Turn **Demo mode** on if a real bill is on screen: it blurs the file name, dates and meter readings.
5. The backup recording is in `docs/demo/` (or the team drive). Have it open in another tab.

## The story (what to say and do)

**1. The problem (30 s).** Home page. "Utility bills are hard to check. BillWakeel reads a bill, recalculates it from the published
tariff, and only reports a difference when it can cite the clause."

**2. A real, correct bill (90 s).** Upload `iesco_002.jpg`. While it reads (about 10 s): "The photo goes to Google's Gemini to be read, and is deleted
from our server as soon as it has been read." Show the form: "The AI reads the values; the user can correct anything." Set **Consumer status** to
*Unprotected* (the hint under it explains why it matters). Press *Save corrected details*.
- The four steps appear: read, checked against the tariff, citations verified, compared with earlier bills.
- Result: **no discrepancies**, with an honest list of what was *not* checked (surcharges taken from the bill, lines the app does not calculate).
- Point out: energy, duty and GST were recalculated from the SRO 279 tariff and match the printed amounts. The same is true of the other real IESCO bill that itemises its charges (`iesco_001`).

**3. The same bill with one error (90 s).** Scroll to the charges, add Rs. 500 to **GST**, press *Save corrected details* again.
- A finding appears: the billed amount, the expected amount, the difference, and the **quoted clause with its source link**.
- Say: "The model never decides whether a charge is wrong. Code does the arithmetic; an independent check verifies the citation; the model only words the sentence."

**4. The dispute letter (90 s).** In *Dispute letter* press *Draft letter* (Polite). Then choose **No More Mr. Nice Guy** and press *Draft again* (it asks before replacing edits).
- Same amounts and clause in both; only the connecting wording changes. Blunt is direct, never accusing or threatening.
- The disclaimer is always visible. *Where to file a complaint* shows the verified contact, with the page it came from. "Nothing is sent by the app."

**5. What it will not check (60 s).** Upload `lesco_001.jpg` then `sngpl_001.jpg` (press *Save* on each).
- LESCO July 2024: "not checked: older than the tariff data we have". Gas: "only electricity bills can currently be checked".
- Say: "When it cannot check, it says why. It never shows a clean result for a bill it did not check."

**6. History, privacy (45 s).** History page: the chart (units, or amount payable), the list, *Delete this bill* and *Delete all my data*.
"The photo is not kept. The values read from a bill are saved in this browser's history until the user deletes them."

## If something goes wrong

| Problem | What to do |
|---|---|
| The model is slow or fails ("Could not read" / rate limit message) | Say so plainly: the free tier is limited. Re-upload the same bill: it is served from the session cache, with no model call. If it still fails, switch to the backup recording. |
| Server unreachable | The app shows "Could not reach the BillWakeel server" with *Try again*. Switch to the backup recording. |
| A step shows "Failed" | It does not hide earlier results. Explain that each step reports its own state. |
| Wi-Fi is down | Backup recording. |

## Questions you should be ready for (honest answers)

- **How many real bills did you check?** 16 real bills are in the golden set. Only 2 of them (`iesco_001`, `iesco_002`) print itemised charges the app can compare, and both match the tariff
  once the consumer status is set. Two more (`iesco_003`, `lesco_003`) run through the check but print only summary totals, so nothing is compared on them. The
  rest are skipped with a reason (unsupported company or gas, older than our tariff data, issued before the tariff was notified, cropped, time-of-use). See `docs/eval/2026-12-11-full-eval.md`.
- **How accurate is it?** On the synthetic seeded set: precision 100%, recall 100% (72 of 72), every citation valid, no uncited finding, no finding on any clean bill. Extraction field
  accuracy on the 16 real bills: 97.1%. The seeded set is synthetic (its clean values come from our own engine); the real-bill evidence is the 2 itemised IESCO bills matching exactly. Say plainly that this is thin.
- **Does it store my personal details?** The prompt tells the model to leave out names and account numbers, but that is the model following an instruction, so we do not claim none are
  ever stored. The photo is deleted after reading; the numbers read are saved in the user's own history and can be deleted at any time.
- **Why not use the model to decide if a charge is wrong?** Because it can be wrong or be talked into things; code does the arithmetic and a separate check verifies the citation.
- **What is not covered?** Time-of-use bills, net metering, commercial bills in the golden set, gas and water (not built), distribution companies other than K-Electric, IESCO and LESCO (dropped on purpose), and
  reading peak/off-peak units. The prompt does not reliably flag a cropped bill (the bill is still skipped because its tariff code and load are missing).
- **Is it deployed?** Not yet: `docs/deployment.md` is the runbook and the backend image was built and run locally.

## Rehearsal log

| Run | Date | Result |
|---|---|---|
| 1 | 2026-12-11 | 11 of 11 checks passed, 107 s (three real bills read with the model) |
| 2 | 2026-12-11 | 11 of 11 checks passed, 71 s (cached reading of the first bill) |

Re-run it any time, with the backend and frontend up: see the header of `docs/demo/record_demo.mjs`. It writes a new video and exits non-zero if a check fails.
Recordings are not committed (about 6 to 9 MB each); re-record after the last merge so the video shows the final screens.
