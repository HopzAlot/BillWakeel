# Engineering decisions

One entry per decision: date, decision, rationale.

## 2026-10-13: Arithmetic lives in code, not the LLM
A deterministic Python engine recalculates bills from structured tariff data. The LLM extracts, explains and writes, never computes. This is the main hallucination defence.

## 2026-10-13: Stack is FastAPI + React (Vite)
FastAPI fits the Python AI ecosystem (LangChain, Pydantic). React gives a flexible UI.

## 2026-10-13: Letters are never auto-submitted
No public submission API exists, and a human should own a dispute. The user reviews and sends.

## 2026-10-24: Pin Gemini model to gemini-3.5-flash-lite, not gemini-3.8-flash
Free tier for gemini-3.8-flash is 5 RPM / 20 RPD (confirmed via AI Studio's rate-limit dashboard) — nearly unusable for eval runs across 10 sample bills plus team testing. gemini-3.5-flash-lite has 15 RPM / 500 RPD. Switched locally via .env; backend/config.py's hardcoded default and .env.example still need updating to make this the team-wide default.

## 2026-11-14: Tariff corpus embeddings use a local model, not the Gemini embedding API
Chunking and embedding the tariff documents (SCRUM-30) could mean many embedding calls, repeated often during development. Calling Gemini for this adds a third rate-limited dependency on top of extraction and grounding, after free-tier limits already caused real problems in Sprint 1. Using a local model (sentence-transformers) instead: free, offline, no rate limit. Gemini is still used for the Grounding Agent's actual reasoning and citation step, just not for embeddings.

## 2026-11-16: "Second bill layout" means SNGPL gas bills; extraction stays on prompt v1 (SCRUM-32)
SCRUM-32 extends extraction to the SNGPL gas layout, using the 4 anonymised sngpl_* samples
already in data/samples/. The eval gained a --utility option and a gas-only units tolerance of
0.001 HM3, because the electricity tolerance of 1 unit would accept almost any gas value.
Prompt v1 already reads every gas-specific field correctly (4/4 schema-valid, see
docs/eval/2026-11-16-extraction-gas.md), so no v2 was written. Rejected: adding a new
electricity DISCO layout (no samples yet), and a v2 prompt only to fix provider names
(not a gas-layout problem and it would also change electricity results).

## 2026-11-21: Findings UI built against the proposed Finding contract (SCRUM-34)
FindingsView renders the Finding/FindingsResponse fields from brief section 8.4 unchanged (charge_name, billed/expected/difference, clause_id, clause_text, source_url, confidence). If Rehan changes a field name in backend/models/finding.py, only frontend/src/components/FindingsView.jsx and services/mockFindings.js need updating. VITE_MOCK_FINDINGS (populated|empty) lets the UI be demoed before /findings is live; it is unset by default so the real endpoint is used.

## 2026-11-22: Recalculation engine follows the extended tariff schema; provisional Rs. 1 tolerance (SCRUM-29)
backend/services/tariff_engine.py recalculates a bill from a TariffSchedule and a
TariffCalculationInput (SCRUM-28) in plain Python: energy through the slabs using the
schedule's billing_method (TOU tariffs price peak and off-peak units separately), then the fixed
charge (a slab's own fixed charge overrides the schedule's), a minimum-charge top-up only when no
fixed charge applies, per-unit adjustments, then taxes. Tax bases are looked up in a fixed table
that includes the exact wording used in the tariff files; any other basis raises an error instead
of being guessed. Tariffs that only publish a rate range, or are derived from another tariff
(rate_multiplier, derived_from_base_tariff), also raise an error rather than giving an
approximate total. A sanctioned load outside the tariff's range is returned as a warning, not an
error, because some load limits in the data still need checking. A recalculated total within
Rs. 1 of the billed total counts as a match; provisional until real bills are checked. Rejected:
Decimal arithmetic (rounding every line to paisa is enough at bill scale).

## 2026-11-25: Grounding Agent matches at the charge-line level; Finding gets an `explanation` field (SCRUM-31)
`ground_bill()` matches each printed charge line to the one engine-computed component it's about
(energy, fixed charge, or a named tax/adjustment), by exact alias after normalizing punctuation —
not fuzzy/substring matching, because "GST" and "GST on FPA" must never match the same component.
A charge the engine doesn't model yet (FCA/FPA, FC/NJ surcharges — SCRUM-28's `adjustments` arrays
had no entries at all as of 2026-11-25, see the next entry) is left unmatched and produces no
finding, rather than guessing. The citation gate (drop a finding if the best retrieved chunk
scores below 0.3 cosine similarity) runs before any Gemini call, in code, not as a prompt
instruction.

Deviation from the proposed Brief §8.4 `Finding` schema: added `explanation: str` (Gemini's
non-accusatory phrasing) as its own field, separate from `clause_text` (the retrieved clause,
verbatim, never edited by the LLM). The brief's step 2 requires Gemini to phrase each finding in
non-accusatory wording, but the proposed schema had nowhere to put that sentence without
overwriting the exact quoted source text SCRUM-33/34 need to display as the citation.

Also: `BillExtraction` has no `consumer_status` field (lifeline/protected/unprotected), so
`services/bill_to_tariff.py` defaults it to `"protected"` for A-1(a) bills only (the one tariff
code the structured JSON splits by status) and surfaces the assumption as a warning. Flagged for a
future extraction-prompt version, same as the known total_payable_after_due_date tier bug — not
fixed here.

## 2026-11-25: Add K-Electric's Quarterly Tariff Adjustment to the tariff JSON; FCA/FC/NJ still not modeled (SCRUM-31)
Flagged during SCRUM-31 review: SCRUM-27/28's sources table said S02, S04, S05 and S07 were still
"TO DOWNLOAD", but S02 and S03 had actually been downloaded during SCRUM-28 and never logged.
Fixed by downloading the genuinely-missing ones (S04 IESCO rebasing, S05 LESCO rebasing, S07 the
K-Electric/XWDISCO Q1 CY2026 quarterly adjustment SRO) and correcting `sources.md`/`sources.csv`.

Of those, only S07 was usable as-is: it gives one clean, single number (Rs. -1.9857/kWh, valid
June-August 2026 only, confirmed against the primary Gazette notification) that fits
`TariffAdjustment`'s schema (a flat `rate_pkr_per_unit`). Added to every K-Electric tariff file
except lifeline and prepaid ones (both explicitly excluded by the SRO's own text).

Follow-up the same day: a flat rate with no effective window is actively dangerous once a
schedule outlives one quarter — it would silently misapply June-August's QTA to a December bill.
Rather than bury that caveat in the adjustment's name string, extended the schema properly:
`TariffAdjustment` gained `effective_from_month`/`effective_to_month` ("YYYY-MM", inclusive,
either end optional), and `TariffCalculationInput` gained `billing_month` (same format as
`BillExtraction.billing_month`, threaded through by `services/bill_to_tariff.py`). `calculate_bill`
now skips a time-bounded adjustment outside its window — or when `billing_month` isn't known at
all — and records why in `BillCalculation.warnings`, rather than guessing. `grounding.py`'s
component-matching resolves a tax/adjustment's own canonical key by keyword (e.g. anything
containing "qta") rather than exact slug, so the match stays stable if the JSON's wording changes.

Deliberately NOT added: FCA/FPA (the guide itself calls it "variable monthly," with no single
rate — S02's 51-page decision has the formula, not a number for any specific month, and
inventing one would break the "never invent a tariff rate" rule) and the FC/NJ surcharges
(published as ranges, and FC is slab-dependent — `TariffAdjustment` only supports one flat rate).
S04/S05 (IESCO/LESCO rebasing determinations) are about base tariff rates, not adjustments, and
weren't used here — see the next entry for what they'd actually be for.

## 2026-11-25: IESCO/LESCO bills resolve against the K-Electric-sourced schedule; no new JSON files needed (SCRUM-31)
Checked whether IESCO/LESCO needed their own structured tariff files built from S04/S05 before
either could be recalculated. They don't, for the national-uniform-schedule categories: Pakistan's
electricity tariff is one federally-subsidized uniform schedule across all XWDISCOs and K-Electric
(`data/tariffs/raw/*/tariff_extract_2026.md` are byte-identical in rates across all three DISCOs,
differing only in front-matter and the applicability note), and every K-Electric tariff JSON
already declares `"discos": ["K-Electric", "IESCO", "LESCO"]` (with the exact exclusions you'd
expect: SCARP tariffs exclude K-Electric, Rawat Lab is IESCO-only). `select_tariff` already
filters on a schedule's own `discos` list, not its folder.

The actual bug was in `api/bills.py`'s `/findings` endpoint: it called `load_tariff_schedules` on
`data/tariffs/structured/<disco>/`, scoped to one DISCO's own folder, so an IESCO or LESCO bill
404'd even though a matching schedule already existed one folder over. Fixed by loading every
schedule from every subfolder and letting `select_tariff` do the filtering it already does.
Verified against a real anonymised IESCO sample bill, end to end through the actual endpoint.

Still a real gap, unaffected by this fix: S04/S05 (IESCO/LESCO's own NEPRA rebasing
determinations) would matter if either DISCO's actual rates ever diverge from the uniform
schedule - at that point a DISCO-specific file would need to coexist with (and take precedence
over) the shared one, which `select_tariff` doesn't yet have a rule for (today it would raise
"ambiguous" on a tariff_code+status that matches two files, which is at least a safe failure, not
a silent wrong answer). Nobody has transcribed S04/S05's annexures to check whether that's
actually the case.

Because this changes GST's basis (GST is 18% of energy + fixed + adjustments) for every
non-lifeline, non-prepaid K-Electric category, `tests/unit/test_tariff_engine.py`'s two domestic
bill tests (SCRUM-29, Swati's) needed their expected totals corrected too — the engine logic
itself didn't change, only the data it now has to work with.

## 2026-11-25: Consumer rates come from SRO 279's uniform schedule, not DISCO determinations (SCRUM-31)
Checked the structured tariff rates against the primary source (SRO 279(I)/2026: Annex-A-1 for
XWDISCOs, Annex-C for K-Electric) instead of only the secondary guide. The government-applicable
variable rates in Annex-A-1 match the K-Electric schedule in Annex-C, so IESCO, LESCO and K-Electric
sharing one set of files is confirmed. The per-DISCO determinations (S04 IESCO, S05 LESCO) and the
DISCO annexes set NEPRA-determined tariffs, which differ from what consumers are billed. This
supersedes the "still a real gap" note in the IESCO/LESCO entry above: S04/S05 should not be
transcribed into consumer tariff files. Fixed from the same check: A-1(c) prepaid residential
42.13 -> 42.12, prepaid bulk 35.72 -> 44.87 (it held the industrial rate), and the missing minimum
monthly charges for A-1 lifeline (Rs. 75) and D-1(a) SCARP (Rs. 2000). Limits: the lifeline value
is the single-phase one (three-phase is Rs. 150, which the schema cannot express); the Rs. 2000
agricultural minimum is not applied to D tariffs that carry a per-kW fixed charge, because the
engine only tops up when there is no fixed charge. Still open: K-Electric Rawat Lab file says
33.75, which does not match the scanned schedule (appears to be 42.25, not yet confirmed by a
person); no file exists for prepaid agricultural/SCARP supply; Annex-C also prints non-TOU B-3 (27.00) and
B-4 (26.43) rows for K-Electric that Annex-A-1 does not and our files do not carry.

## 2026-11-25: Quarterly adjustments cover Dec 2025 to Nov 2026; agricultural minimum is a floor (SCRUM-31)
The tariff files held only the June-August 2026 adjustment, so bills from other months were
recalculated without one. Added SRO 2408 (+0.3298, Dec 2025-Feb 2026), SRO 459 (+0.3504, Mar-May)
and SRO 1501(I) (+0.5194, Sep-Nov); each notification extends to K-Electric. The KE page's
"SRO 150" is SRO 1501(I), so base rates are unchanged. Windows are matched on `billing_month`;
a late-issued bill may legitimately carry an adjustment a month later, which the engine does not
model, and SROs 459/953/1501 also exclude incremental-consumption units, which bills do not
identify to us. Nothing is recorded after November 2026. Added `minimum_charge_includes_fixed`
so the Rs. 2,000 agricultural minimum applies as a floor on energy plus fixed charges: this is our
reading of "minimum monthly charges ... even if no energy is consumed", chosen because the
schedule's A-1 note excludes fixed-charge consumers and the D note does not. This supersedes the
engine limit in the SRO 279 entry above. Tariff `source` fields now point at SRO 279. Not added:
K-Electric non-TOU B-3/B-4 rows (same codes as the TOU files, so lookup would become ambiguous).


## 2026-11-25: Official SRO rows replace out-of-date guide rows in the retrieval index (SCRUM-31)
The clause text quoted in findings came from copies of the team guide, which disagrees with the
notified schedule for B-5, D-2(b), E-1(i), E-1(ii), E-2, G, H and Rawat Lab and knows only the
June-August adjustment, so a finding could quote a clause contradicting its own expected amount.
`data/tariffs/raw/_official/sro_rows_2026.md` now holds those rows; each `Supersedes:` label drops
the matching guide row at index time, and the guide extracts stay verbatim. Rejected: editing the
extracts (they are documented as unchanged copies) and boosting official scores (the wrong row
would still be retrievable). `retrieve` takes `billing_month` so only that quarter's adjustment can
be cited, and findings link the clause's own SRO. Also fixed: similarity ranking alone often cited a
neighbouring tariff's row (e.g. C-2(a) for an A-1(a) energy charge), because the rows read alike.
Citations are now pinned in code: energy and fixed charges to this tariff's row printing the rate
used, GST, Electricity Duty and QTA to their own line. An exact match replaces the 0.3 similarity
bar, since correct lifeline rows score about 0.26. Electricity Duty findings are dropped for
categories not at 1.5%, as no clause we hold states 1% or 2%. Clauses still taken from the guide
have no URL of
their own and fall back to the tariff file's SRO 279 link, which does not cover GST or Electricity
Duty.

## 2026-11-25: Tax clauses must carry their own official source (SCRUM-31)
Follows the entry above and closes its two limits. GST is now cited from SRO 179(I)/2023 (17% to
18%), and K-Electric's Electricity Duty from its tariff page, which states all five category rates,
so commercial and agricultural findings are kept again. A tax or adjustment clause with no source
of its own is dropped rather than shown with the SRO 279 link, which does not contain it. Cost:
IESCO and LESCO Electricity Duty findings are now dropped, since we hold no official source for
their duty. The GST row states the standard rate only, not exemptions.

## 2026-11-25: Prepaid agricultural tariff added at 33.15; IESCO/LESCO Electricity Duty left uncited (SCRUM-31)
The SRO 279 scan could be read as 33.15 or 33.18, so the rate was taken from IESCO's own tariff
guide (headed SRO 279), which prints 33.15 as text and agrees with the other rows checked. For
IESCO and LESCO Electricity Duty no official document could be opened: punjablaws.gov.pk pages
returned 404. Search-result excerpts of the Punjab Finance Act 1964 give 1.5% domestic and
commercial, 1.0% industrial and agricultural, which, if current, means the shared files' 2%
commercial and 1.5% industrial (K-Electric's rates) are wrong for IESCO and LESCO. Not changed:
excerpts are not a source, and the files cannot yet hold per-DISCO taxes.

## 2026-11-25: Electricity Duty differs by province; IESCO and LESCO use the Punjab rates (SCRUM-31)
Supersedes the "left uncited" part of the previous entry. The Punjab Gazette copy of the Finance
Act 2007 gives domestic and commercial 1.5%, industrial undertakings and agricultural tube wells
1%. The shared tariff files applied K-Electric's 2% commercial and 1.5% industrial to IESCO and
LESCO, overstating the expected duty. `TariffTax` gained an optional `discos` list, and the A-2 and
B files now carry one duty line per province; both Punjab DISCOs cite the Act. Rejected: separate
tariff files per DISCO, which would duplicate every rate. Limits: IESCO also serves Islamabad,
which the Punjab Act does not itself cover and we have not checked; the C (single-point) files keep
2% for all, since the schedule has no such category, so IESCO/LESCO duty findings there are
dropped; only Finance Acts were searched, not other government notifications.

## 2026-11-25: Consumer status, GST base and Punjab duty base corrected against real bills (SCRUM-31)
Both anonymised IESCO bills produced false findings or failed. (1) Status was guessed "protected".
It is now unprotected above 200 units, otherwise taken from whichever rate reproduces the printed
energy charge; failing that, dependent charges are not checked. This reads the utility's
classification and cannot verify it (SCRUM-51 still needed). `FindingsResponse` gained `warnings`.
(2) GST is charged on the whole supply including surcharges and Electricity Duty. We hold no
official surcharge rates, so the printed amounts are used and flagged as unchecked; rejected:
hard-coding Rs 3.23/kWh from two bills and news reports. (3) IESCO and LESCO duty is charged on
energy plus the quarterly adjustment. Evidence for (2) and (3) is two bills from one DISCO, matching
to within a rupee. K-Electric's duty base is unchanged for want of a K-Electric bill. The earlier
seeded eval missed all of this because its "clean" amounts came from the engine.

## 2026-11-25: Tax bases also match a HAZECO bill; full company names accepted (SCRUM-31)
Adds evidence to the entry above: sample hazeco_001 (A-1a protected, 145 units) prints energy 1639,
fixed 600, FC surcharge 62, QTA -288, duty 20, GST 366. Duty is 1.5% of energy plus QTA, and GST is
18% of energy, fixed, surcharge, QTA and duty. Its surcharge is about Rs 0.43/kWh, unlike the 3.23
on the unprotected IESCO bills, which confirms surcharge rates depend on the consumer. Separately,
`normalize_disco` only accepted short codes, while the Extraction Agent returns full names, so a
real uploaded IESCO bill would have been rejected; it now matches both.

## 2026-11-25: Household status inference and extraction prompt v2 reverted until their sprint (SCRUM-31)
Supersedes point (1) of the "Consumer status, GST base..." entry. Working out lifeline, protected or
unprotected from one bill belongs to SCRUM-51, so it was removed. We did not go back to guessing
"protected", which raised false findings: for A-1(a), energy, fixed charge, GST and duty (and QTA at
100 units or less) are now not checked, with a warning. Cost: household bills get little checking
until SCRUM-51. Extraction prompt v2 was also reverted (it was never pushed); v1 stays, with its
known late-payment total bug, for the sprint it was deferred to.

## 2026-11-26: Findings UI follows the live /findings contract, including warnings and explanation (SCRUM-34)
Supersedes the 2026-11-21 entry "Findings UI built against the proposed Finding contract (SCRUM-34)", which said the
contract was used unchanged and that /findings was not live. GET /bills/{bill_id}/findings is now in dev, and SCRUM-31
added two fields to backend/models/finding.py: Finding.explanation and FindingsResponse.warnings. FindingsView now shows
every warning as received under "Not checked or assumed", whether or not there are findings. When warnings exist, an
empty result reads "No discrepancies in the charges we could check", and recalculated_total_pkr is labelled as an
estimate based on those assumptions, not a check of the bill total, because the old wording suggested the whole bill
had been checked (data/samples/iesco_001 returns no findings, two warnings and a recalculated total of 3644.35 against
a billed Rs 7,626). Findings are cleared when the user edits the extraction, so they never sit beside changed values.
VITE_MOCK_FINDINGS now turns mocking on only for "populated" or "empty", and the screen shows a "Demo data" label.
Rejected: hiding the recalculated total (kept, with a label), and changing the backend or the API contract.
## 2026-12-06: Independent guardrails verify findings before display (SCRUM-44)

Added `backend/services/guardrails.py` to independently validate generated findings before they are displayed. A finding must have at least medium confidence, consistent arithmetic within the provisional Rs. 1 tolerance, an exact clause ID and text match in the correct DISCO's tariff index, and a clause effective for the bill's billing month. Its source URL must be a valid HTTP(S) URL and match the indexed chunk URL when one is available. An optional `trusted_urls` allowlist can further restrict accepted source URLs. Duplicate findings are removed. Findings containing accusatory wording (fraud, cheat, steal, illegal or scam) are rewritten in neutral language. Every rejected finding adds a warning to `FindingsResponse.warnings`.

Added `check_bill()` to identify bills that cannot safely be checked, including unsupported utilities/providers, missing or invalid billing months, missing tariff details, invalid units/load, and missing charge lines. It also warns when extracted charge lines do not reconcile with the printed current bill total or when the bill is later than the latest quarterly adjustment recorded in the corpus.

The E2 guardrail also rejects bills whose billing month predates the earliest effective tariff coverage in the selected provider's tariff index. This uses the tariff corpus rather than a hardcoded cutoff date. For example, `lesco_001` (July 2024) is rejected because the available tariff coverage starts in December 2025. If tariff coverage cannot be inspected, a warning is added instead of assuming coverage is valid. Tests cover both an older bill and a bill within the available coverage.

Rejected: allowing low-confidence or weakly supported findings through with a warning; they are withheld instead. The guardrails do not change the shared Finding/FindingsResponse contract or tariff retrieval implementation.

Validation: 33 focused guardrail tests passed, and 4 real-bill tests passed. Windows-native test execution remains affected by the existing Windows Application Control block on `torch_python.dll`.

## 2026-12-06: Sprint 3 shared contracts added in one PR (SCRUM-41)

New files `models/anomaly.py` (AnomalyFlag, owner Swati), `models/letter.py` (Tone, LetterRequest,
LetterResponse, Rehan), `models/routing.py` (ComplaintDestination, Baig) and `models/pipeline.py`
(PipelineStep, PipelineResponse, Rehan), exactly as in section 6 of the Sprint 3 briefs. `BillExtraction`
gained `consumer_status`, `document_incomplete` and `reading_type`; all default to "not shown" (None, False,
None), so stored and sample data still load. Nothing fills them yet: extraction prompt v2 (SCRUM-51) does.
The recalculate-and-ground logic moved from `get_findings` into `services/findings_service.py`
(`compute_findings`) so the endpoint and the pipeline share it; behaviour unchanged (201 tests passed before
and after). It raises `TariffEngineError`, which the endpoint turns into 422 and the pipeline will turn into a
skipped step. Not included: `detect_anomalies` (Swati), `verify_findings` (Ayesha), CRUD `list_history` (Baig).
Open: the owners have not yet confirmed field names; changing one now needs the owner and the group.

## 2026-12-08: Split charge lines compared once; unchecked lines named (SCRUM-41, edge case E3)

A bill can print one component on several lines (k-electric_002 prints "Uniform Quarterly Adjustment"
twice; time-of-use bills split energy into peak and off-peak). `ground_bill` compared each line with the
whole expected amount, so a correctly billed component gave false findings. Lines are now grouped by
component and their sum is compared once. One finding covers the group: its `charge_name` joins the printed
names with " + " (e.g. "Qtr tariff adjustment + Qtr tariff adjustment") and `billed_amount_pkr` is the sum.
No field or type changed, but the frontend (SCRUM-34/42) and the guardrails' duplicate check (SCRUM-44)
should expect joined names. Two silent cases now add a warning: lines that match no component the app
calculates (fuel adjustment, surcharges, summary-only lines such as "Total Electricity Charges"), so a
summary-only bill like iesco_003 no longer looks clean; and a difference that cannot be tied to a published
clause, which is still not shown as a finding. Known gap: if extraction reads one line twice, the copies are
added together. K-Electric line names (E8) are not recognised yet, so no real bill exercises E3 so far.

## 2026-12-08: K-Electric charge names recognised (SCRUM-41, edge case E8)

K-Electric prints "Sales Tax u/s 3(1)" (GST; section 3(1) of the Sales Tax Act 1990 is the standard rate),
"Uniform Quarterly Adjustment" (QTA), "Variable Peak"/"Variable Off Peak", and its energy line with the slab
in the name, e.g. "Variable Upto 100 Units (Protected)". None was recognised, so those lines were silently not
checked. They now map by exact wording, plus one narrow pattern for the slab-named energy line that refuses any
name mentioning a tax, duty, surcharge or adjustment. `charge_component_key` in `services/charge_names.py` is
now the one place that decides this. Evidence, sample k-electric_001 (read as A-1(a) protected): energy 822.12
and QTA 25.72 match the engine exactly. Found on the same bill, not fixed here:
(1) It was issued on 8 Jan 2026, before SRO 279 (12 Feb 2026) set a Rs. 200/kW fixed charge for protected
households; the bill prints no fixed charge and says the rebasing will be adjusted later, so its GST (161.03,
18% of energy + QTA + PHL surcharge + duty) would get a false finding. Recorded as a strict xfail; it belongs
to E2 (SCRUM-44), which should compare the issue date with the tariff's notification date, not only its
effective date. (2) K-Electric duty is 1.5% of energy + QTA + PHL surcharge (13.22); the engine uses energy
only (12.33). One bill, under the Rs. 1 tolerance here, but wrong on larger bills. Still not reachable from
the app until E7 maps "A1-R".

## 2026-12-07: Consumer status read from the bill, never inferred (SCRUM-51)

Extraction prompt v2 fills `consumer_status` only when the bill prints it (Lifeline, Protected,
Unprotected/Non-Protected), plus `reading_type` and `document_incomplete`. `build_calculation_input`
passes the status to the engine, and `withhold_status_dependent_checks` now withholds nothing for A-1(a)
when the status is known, so energy, fixed charge, GST, duty and QTA are all checked. When the bill does
not print it, the 2026-11-25 behaviour stays: those charges are not checked and a warning says so.
Rejected: working the status out from units or from which rate reproduces the energy charge, which
reads the utility's own classification back and raised false findings before. v1 stays in the repo.
Review follow-up (PR #31): v2 also forbids personal and account identifiers in every field, including
`notes` (Sprint 3 brief section 11). A status that cannot apply at the bill's units (protected above 200,
lifeline above 100) now stops the check with a plain message asking the user to check the status, instead
of an engine error such as "above the last slab". Only iesco_003 (Unprotected) and k-electric_001
(Protected) print a status, so only their ground truth sets `consumer_status`; the extraction eval now
scores it, which also checks that v2 returns null where the bill prints none.

## 2026-12-09: Extraction v2 tightened from its own eval (SCRUM-51, second review of PR #31)

The first v2 eval (kept as docs/eval/2026-12-09-extraction-electricity-v2-before-review.md) showed v2
guessing in four places, so v2 (not yet merged) was tightened rather than released as is:
(1) k-electric_002's header is cropped, and v2 returned the MDI value 1 as the sanctioned load; the load now
comes only from its own label and is null when that is not visible. (2) lesco_002 is net metering with four
meter registers and no printed total; v2 returned the first register (1,329) as the bill's units. With several
meter rows and no printed total, units and both readings are now null. (3) iesco_001's by-due total was read
from the after-due line (7,935 for 7,626), and four bills took the later "After <date>" amount as the first
after-due total (the known v1 bug); both labels are now spelled out. (4) Black redaction boxes are not an
incomplete bill. The eval now also scores `reading_type` and `document_incomplete` (k-electric_002 is the
only incomplete sample; none marks its reading type), takes `--prompt` to run an older version on the same
bills, names its results file by prompt version and writes UTF-8 (Windows wrote "—" as an invalid byte).
Status rule tightened after this review: `consumer_status` is filled only when one of the words Lifeline,
Protected, Unprotected, Un-Protected or Non-Protected is printed as the consumer's status. hazeco_002, which
prints none, was read as "unprotected" before; the rerun gives consumer_status 11/11 and 152/165 overall
(docs/eval/2026-12-09-extraction-electricity-v2.md).
Known issues, next sprint:
- k-electric_002: units_consumed is null although "16 units" is printed (the several-meter-rows rule
  overreaches when a total is printed), billing_month is null, and the cropped header is not marked
  document_incomplete. Low impact for now: the bill is rejected for its missing tariff code and load.
- hazeco_004: sanctioned_load_kw went from 1.0 to null, probably because "load never MDI" is too strict.
- hazeco_001: provider read as "HAZACO", and the payable totals were taken one column to the right
  (by-due 2586 for 2485, after-due 2686 for 2586). The provider does not affect findings; the totals do not
  feed the tariff check either, but they are shown to the user.
- iesco_001: tariff_category read as "A1a(01)" without the dash (v1 does the same); the code normaliser
  accepts it.

## 2026-12-09: Anomaly Agent v1 uses statistics only, with template explanations (SCRUM-37)

`agents/anomaly.py` implements `detect_anomalies(current, history)` from the SCRUM-41 contract. Baseline: the
median of up to the last 6 earlier bills of the same utility (at least 3 needed); the median ignores one odd
month better than the mean. A spike is at least 1.5x the baseline and at least 50 units (electricity), 0.1 HM3
(gas) or Rs 1,000 higher, so small bills do not trigger it. Amount uses payable-by-due-date minus arrears, and
is flagged only when units did not also spike, so one cause is not reported twice. `estimated_reading` comes
from `reading_type` (prompt v2, SCRUM-51). Explanations are fixed templates in code: no Gemini call, no invented
numbers, no extra free-tier use; wording says "worth checking", never that the bill is wrong. Tested on the
usage history printed on iesco_001 (no flag) and iesco_002 (323 units vs 172, flagged). Limits: summer use can
trigger a real-but-expected spike (a same-month-last-year baseline needs 12 months of history); the live app
only has history once SCRUM-42 stores it, until then only `estimated_reading` can fire. Rejected for v1: an
LLM-written explanation (can come later as prompts/anomaly/v1.md).

## 2026-12-09: Anomaly baseline checks last year's month and uses 12 months of history (SCRUM-37, review of PR #35)

iesco_002 (July 2026, 323 units) was flagged against a Jan-Jun median of 172, but the same bill shows July
2025 at 532: normal summer use. When the same month last year is in history, a spike (units or amount) must
now also be at least 1.5x and 50 units (Rs 1,000) above that month, and the explanation names it. Only bills
from the 12 months before the current one are used, so a bill from two years ago is neither baseline nor
"last year". The amount-spike text no longer says usage did not rise when this month's units are unknown.
Second review (PR #35): a same-month-last-year bill is used only when its units (or amount) are above 0;
a zero month, such as the empty months in k-electric_001's history, says nothing about the season and is
ignored, so the 6-month median decides alone. A billing month that is not YYYY-MM (the form accepts any
text) is treated as missing: no history, no crash, but an estimated reading is still flagged; history bills
with such a month are skipped. The amount text says usage did not rise as much only when units are known
and did not spike against the median.

## 2026-12-09: K-Electric code "A1-R" read as A-1(a) only under 5 kW (SCRUM-41, edge case E7)
K-Electric prints its own code "A1-R" (sample k-electric_001), which normalised to "A-1" and found no tariff.
No official document we hold or could find defines it: SRO 279, the NEPRA decision and K-Electric's saved
tariff page do not contain it, and K-Electric's FAQ page names no code (a web search summary claiming it does
was checked against the page and was wrong). Evidence is the bill itself: 2 kW, energy line "Variable Upto 100
Units (Protected)" at Rs. 10.54, the A-1(a) protected rate. So `resolve_tariff_code` reads "A1-R" as A-1(a)
only for K-Electric and a sanctioned load under 5 kW, the official A-1(a) range (A-1(b) starts at 5 kW), and
always adds a warning saying so. At 5 kW or more, or with no load, it is refused with a plain reason.
Consequence: k-electric_001 now reaches grounding and gets a false GST finding (161.03 billed, 232.87
expected), because it was issued on 8 Jan 2026, before SRO 279 (12 Feb 2026) set the fixed charge included in
the GST base. That is E2 (SCRUM-44, issue date vs notification date). The E2 issue-date rule was added in the same PR (see the 2026-12-11 entry), so the two ship together.

## 2026-12-09: Unusable bill values give a plain 422, never a server error (SCRUM-41, edge case E4)

Negative units (net metering), and a sanctioned load of 0 or below, reached the engine's input model and
crashed `GET /bills/{id}/findings` with a 500. `build_calculation_input` now checks them first and raises
`BillValueError`, a `TariffEngineError` subclass, with a message that tells the user what to check;
the endpoint returns that message alone as a 422, without the "Could not match this bill to a tariff"
prefix, which would be wrong for these. Zero units stays valid (an empty house). As a safety net, any other
value the engine's model refuses also becomes a `BillValueError`. The pipeline (SCRUM-41) will report the
same message as a skipped grounding step. Not handled: absurdly large values (e.g. 10^12 units) still
calculate; we have no official upper limit to check them against.

## 2026-12-09: Dispute letters are built by code; the model writes only connecting sentences (SCRUM-38)
`POST /bills/{bill_id}/letter` (body `{"tone": ...}`) returns a `LetterResponse` from `agents/letter.py`.
Code writes every fact: per finding the printed charge name, billed and expected amounts, difference, clause
id, quoted clause and source link, plus the subject, blanks for name, reference number and addressee, and
the disclaimer (not legal advice; figures from the published tariff as recorded in the app; the user reviews
and sends it; nothing has been sent). Gemini (`prompts/letter/v1.md`) writes only an opening, one linking
sentence and a closing, and is given only the tone and the number of charges: no bill text reaches it, so a
charge name worded like an instruction cannot steer it. Its text is rejected if it has any digit, a money word
(rupees, hundred, lakh...), a link, an accusatory word (fraud, cheat, steal, illegal, scam) or is empty or over
400 characters; then it is asked once more, then a fixed template is used and `model` says "template".
Only charges billed above the expected amount are disputed; ones billed below are left out and named in the
disclaimer, and if nothing is above, the endpoint returns 409 with no model call (also when there are no
findings). Findings are recalculated from the current values on every call, so an edited bill never gets a
letter from stale findings. Tone is passed through; only "polite" wording is tuned (SCRUM-39 adds the rest).
Checked with the real model in all three tones (all accepted) and end to end on a seeded K-Electric bill. On
the real samples no letter is produced: the IESCO bills have no findings, and lesco_001's two false findings
(E2) are both under-billed. The endpoint is session-scoped like the other bill endpoints (a bill in another session is a 404) and
runs the SCRUM-44 guardrails before anything is written: `check_bill` first (a bill it cannot check, such as
one issued before the tariff coverage on file starts (E2), gets a 422 and no letter, because the E2 rule
lives in `check_bill`, not in `verify_findings`), then `verify_findings` on the findings, so a letter only
ever contains findings the guardrails accepted.

## 2026-12-09: Bills are stored in SQLite and scoped to a browser session (SCRUM-42)
The `/bills` endpoints kept all state in module-level dicts, so a restart wiped it and every browser saw
every other's bills. SCRUM-42 moves that into SQLite (the models from SCRUM-33, now actually used) and
ties each bill to a session: the frontend keeps a random UUID in `localStorage` and sends it as
`X-Session-Id`; every `bill_id` lookup is filtered by that id, so a bill that is not in the caller's
session is a 404, identical to a bad id — no session can read another's data (Brief §6.6, "a user must
never see another session's bills"). There are no accounts or passwords; clearing `localStorage` starts a
new, empty session. Two design choices: (1) a missing or blank header is never a session: an upload without one is a 400, and every lookup with a
blank id matches nothing, so it can only ever yield an empty list, never leak. (The first version stored
header-less uploads under `""`, which every header-less client shared; fixed in review.)
(2) The `Bill` model gained `session_id` and `created_at`, and `init_db()` now runs an idempotent
`ALTER TABLE` for each — an existing `data/billwakeel.db` from before this sprint is upgraded in place,
backfilling `session_id` with `""` (a reserved value the frontend never produces, so pre-session bills
stay hidden from every user). Per Brief §11 the DB stores the generated on-disk file name, never the
user's original upload name or image bytes. `GET /history` returns a `BillSummary` list (owner Baig) and
`GET /history/{bill_id}` returns the saved extraction, findings and warnings so the History view shows a
bill's last check; findings are saved only on a *successful* recalculation, so a half-failed save never
records a partial result. Saving an edited extraction clears that bill's saved findings and warnings, so
History never shows new values beside a finding from before the edit. `list_history(db, session_id, utility, exclude_bill_id)` is the CRUD the
Anomaly Agent (SCRUM-37) and pipeline (SCRUM-41) consume. Rejected: per-bill server-generated tokens and
a `findings` snapshot table — a plain `save_findings` replace is enough for one user's bills.

## 2026-12-09: Tests run against a per-test in-memory database, not the real file (SCRUM-42)
With the API now reading and writing SQLite, an endpoint test could corrupt the developer's
`data/billwakeel.db`. `tests/conftest.py` adds an autouse fixture that points the app's `get_db`
dependency at a fresh in-memory SQLite (`StaticPool`, so one shared connection) and calls
`init_db(bind=engine)`; `get_db` stays a generator so FastAPI overrides it cleanly. Every `Depends(get_db)`
endpoint is thereby intercepted, and no API test touches the real database. The CRUD unit tests keep their
own `create_engine`/`StaticPool` sessions as before. A `TestClient` that must exercise a 500 (the
failed-save test) is built with `raise_server_exceptions=False`; the default client re-raises.

## 2026-12-09: Complaint destinations come from a data file of verified rows only (SCRUM-40)
`data/routing/complaint_destinations.json` holds the five providers
(K-Electric, IESCO, LESCO, SNGPL, SSGC). Each row was checked against the
provider's official contact page on 2026-12-10; a field the page does not show
is left empty (LESCO's page shows no email or helpline number, so both are
empty, and IESCO has no email). A row is
only served when it records a `source_url` and a `verified_on` date; the
loader screens for those two fields before validating, so the strict
`ComplaintDestination` contract (owner Rehan, tested by
`test_complaint_destination_needs_a_source`) is unchanged and an unverified row
cannot break validation. `GET /complaint-destinations/{provider}`
returns 404 with a plain-language "no verified contact" message when a
provider has no verified row, rather than 500, because a missing contact is an expected state. Provider names are
matched through `normalize_provider` in `services/bill_to_tariff.py`, which
reuses the DISCO pattern table and adds SNGPL/SSGC; a name matching two
suppliers (e.g. "SNGPL SSGC") is ambiguous and 404s rather than guessing.
Rejected: committing guessed contact details (Brief rule 3: never invent an
email, phone or address; unverified fields must stay empty) and a
database-backed table (a reviewed data file is diffable in PRs, which is
exactly where the verification evidence belongs).

## 2026-12-10: Tone changes only the connecting wording of a letter, never a fact (SCRUM-39)
The letter agent already builds every fact in code (charges, amounts, clause ids, quoted clauses, links,
disclaimer) and lets the model write only the opening, one linking sentence and the closing, so a tone can
change nothing but those three sentences. `prompts/letter/v2.md` adds the tone rules: polite is warm,
firm is direct and asks for a prompt reply without naming a date or number of days, and blunt (shown to the
user as "No More Mr. Nice Guy") is short, plain and insistent but never insulting, never implying intent.
v1 is kept for comparison. Each tone also has its own fixed fallback wording in code, so the tone still
works when the model is offline or its text is rejected, and those templates must pass the same checks as
model text. Model text is now also rejected if it contains a threat in any tone (court, legal action,
lawyers, penalties, police, media, "consequences"); the existing checks (no digits, money words, links or
accusatory words) still apply. Prompt tests (`tests/prompt/test_letter_tones.py`) prove that the same
amounts, clause ids and numbers appear in all three tones, with fixed wording and with model text, and
that threats, accusations, insults and invented figures are kept out. With the real model all three
tones were accepted (not the fallback) in two runs each, and the wording differed by tone. UI: a "Draft letter"
button appears only when there are findings, with a tone selector, an editable text box and the disclaimer
always visible. Changing the tone does not touch the text: the user must press "Draft again", and if they
edited the letter they are asked before it is replaced, so edits are never lost silently. A 409 says there is
nothing verified to dispute and does not say the bill is correct. When the findings change (a new save) the
draft is cleared with a notice, because a letter must not describe stale findings. The edited text, not
the original draft, is what the complaint panel copies, prints or puts in the email. Not tested in a browser.
## 2026-12-10: The pipeline runs four steps with explicit states, fails closed, and shares the engine's provider matcher (SCRUM-41)
`POST /bills/{bill_id}/analyse` (`agents/orchestrator.py`, `api/pipeline.py`) runs extraction, grounding,
guardrails and anomaly in that order for a bill in the caller's session, and returns a `PipelineResponse`
with one `PipelineStep` per step. Extraction runs only when the bill has no saved extraction, so a user's
corrections are never overwritten (its step then reads "skipped: already read"). A step ends `ok`, `skipped`
(a known reason it cannot or should not run, always with a plain sentence) or `failed` (something broke).
A bad step never removes earlier results, and a later step still runs when it does not depend on it: anomaly
needs only the extraction and the session's history, so it runs even when grounding is skipped. Grounding is
skipped, with the guardrails' reasons, for a gas bill, an unsupported company, missing details, a cropped
bill (`document_incomplete`) and a bill older than the tariff coverage on file (E2); E4's plain message
(negative units, zero load) is used when the values are the cause. Findings fail closed: if the guardrails
step breaks, no finding is shown, only a warning. If saving to the database fails the results are still
returned with a warning. Extraction failing is the one case that is an HTTP error (429 when the per-minute
model limit is hit, 502 for a failed model call, 422 for unreadable output), because there is nothing to
build on. The same bill cannot be analysed twice at once (a second call gets 409), per process only. No
retries were added: `invoke_with_retry` already retries once on a server error. Not done: a timeout on the
model call, and the lock does not span several server processes.

While running the real golden set, the first run checked 0 of 15 bills: `guardrails.check_bill` matched the
provider by exact string ("IESCO", "KE"), but the model returns the printed company name ("Islamabad Electric
Supply Company"), so every electricity bill was skipped as "provider unsupported". The guardrails now fall back
to the tariff engine's own matcher (`normalize_disco`), so the two can no longer disagree about which company a
bill is from. Golden-set run (`tests/eval/run_pipeline_eval.py`, real model, results in
`docs/eval/2026-12-10-pipeline.md`): 15/15 bills complete (a result for every bill with no manual step,
failed steps counted as not completing). Three bills (the IESCO ones) are checked against a tariff, with no
findings; the rest are skipped with a stated reason. "Completes" measures that a clear result is produced, not that
the extraction or findings are right. Known gap: `k-electric_001` is skipped (K-Electric code `A1-R` is not
mapped until E7 merges, and once it is, E2's SRO 279 timing gives a false GST finding).

## 2026-12-11: Model calls have a timeout, and invoke_with_retry is the only retry (SCRUM-41)
The pipeline entry said a timeout on the model call was not done. A real call with a 0.05 s limit showed two more problems: the
client's own default is 6 internal retries (stacked on `invoke_with_retry`'s one, hiding calls from the per-minute counter), and a
timeout raises the HTTP library's `ConnectTimeout`, which `invoke_with_retry` did not catch, so it would have reached the user
as a 500. `get_llm` now sets `timeout` from `GEMINI_TIMEOUT_SECONDS` (default 45 s) and `max_retries=0`, so `invoke_with_retry`
is the single retry. It treats a timeout or dropped connection like a server error: one retry after 2 s, then a plain `GeminiError`
("Gemini did not answer in time or could not be reached; try again shortly."), which the endpoints already turn into 502 (extraction)
or a step reason, and the letter and grounding agents fall back to their fixed wording. Network errors are recognised by class name
along the exception's bases because the SDK's HTTP library is vendored as `httpx2`; any other exception still propagates. Checked
against the real model: a 0.05 s timeout gave the plain error after 2.4 s, and a normal call still succeeds.

## 2026-12-11: A bill issued before its tariff was notified is not checked (SCRUM-44, edge case E2, done with E7)
Guardrails already reject a bill whose month is before the earliest tariff coverage on file (lesco_001, July
2024). That does not cover a bill inside the coverage window but issued before the tariff was officially
notified: SRO 279(I)/2026 took effect on 1 January 2026 but was notified on 12 February 2026, so a K-Electric bill
issued on 8 January (k-electric_001) was billed under the older rates and says its rebasing will be adjusted
later. Checking it against SRO 279 gave a false GST finding (161.03 printed, 232.87 calculated, because the printed GST base had no
fixed charge). `TariffSource` gained an optional `notified_on` date, set to 2026-02-12 in all 40 structured
schedules (all are SRO 279; the date is from the Gazette notification, `data/tariffs/raw/sources.md` S03).
`compute_findings` now raises a plain `BillValueError` ("issued on 08 January 2026, before the tariff ... was
officially published on 12 February 2026 ... not checked") when the bill's `issue_date` is earlier than the
schedule's `notified_on`; the findings endpoint answers 422, the pipeline marks grounding skipped with that sentence, and no letter is
offered. The rule needs an issue date: a bill with none is still checked, because the billing month alone cannot
say it predates the notification (a January bill can be issued in February). Rejected: a hardcoded cut-off date in
code, and skipping only the GST line (every line that depends on the fixed charge or the rates would still be
compared with rates the bill did not use). The earlier strict xfail for this case is now a passing test, with
the same bill issued after notification as its control.

## 2026-12-11: K-Electric electricity duty is taken on variable charges, not energy alone (SCRUM-41, K-Electric duty base)
The 27 K-Electric duty entries in `data/tariffs/structured/k-electric/` had the basis "Base energy charges only". K-Electric's own
tariff page (saved at `data/tariffs/sources/k-electric/ke_tariff_structure_page_2026-11-25.txt`) says duty is
"Domestic = 1.5% ... of Variable Charges", and the real bill k-electric_001 prints Electricity Duty 13.22, which is exactly
1.5% of energy 822.12 + quarterly adjustment 25.72 + the PHL surcharge 33.54 (881.38); energy alone gives 12.33. The basis is
now "Variable charges: energy + quarterly adjustment + surcharges" (`variable_charges` in `TAX_BASES`), where surcharges are the
unmatched lines taken from the bill, the same ones GST already included. A test on the real bill expects 13.22. Duty is part of
GST's base, so GST moves with it, and the clean values in the seeded-error tests changed (duty 24.59 to 20.27, GST 355.70 to
354.92); they are engine values by design, and the real grounding eval still passes (one seeded finding, caught). Evidence is
one real bill plus the official wording, and "variable charges" is not defined further on the page, so a K-Electric bill with
other variable lines (for example a fuel charge adjustment printed separately) could still differ. Duty differences are never
shown as a finding anyway, because there is no published clause to cite for them; the base matters through GST and the recalculated total.

## 2026-12-11: Time-of-use bills stay unsupported, with a message that says why (SCRUM-41, edge case E9)
Twelve tariff codes in the structured data are time-of-use only (A-1(b), A-2(c), B-1(b), B-2(b), B-3, B-4, B-5, C-1(c), C-2(b),
C-3(b), D-1(b), D-2(b); no code has both a regular and a time-of-use schedule). They price peak and off-peak units separately,
and `BillExtraction` holds one units figure, so a recalculation would need numbers the app does not read; a K-Electric
A-1(b) bill also depends on a consumer status the bill does not print for that code. Handling them properly means reading peak
and off-peak units in the extraction prompt, a contract change beyond Sprint 3, so they stay unsupported. What changed is the
message: the user used to get the engine's internal wording ("peak_units and off_peak_units are required") or, when the
status was missing, "no tariff found". `compute_findings` now raises a plain `BillValueError` ("This is a time-of-use bill
(tariff A-1(b)), which prices peak and off-peak units separately. BillWakeel does not read those two figures from the bill
yet, so this bill was not checked."). The findings endpoint answers 422 with that sentence, the pipeline marks grounding
skipped with it (anomaly still runs), and no letter is offered. Tested for K-Electric and IESCO, with and without a status.

Golden-set re-run on the E7/E2/E9 branch (real model, `docs/eval/2026-12-11-pipeline.md`): still 15/15 complete and 3 bills (the IESCO
ones) checked. k-electric_001 is no longer an unexplained "no tariff found": its code A1-R is read as A-1(a) (E7) and the bill is then
skipped with the issue-date reason (E2). This closes the known gap listed at the end of the pipeline entry above.

## 2026-12-11: Images are deleted once read, users can delete their data, and demo mode only blurs the screen (SCRUM-48)
Until now every uploaded image stayed in `data/uploads` forever (the privacy gap deferred from Sprint 3). Now the stored
image is deleted as soon as the bill has been read successfully, by the extract endpoint and by the pipeline, and the bill row's
`file_path` is set to empty so the database says no image is kept. If reading fails the image is kept so the user can try again;
an image that is never read is deleted after `UPLOAD_RETENTION_MINUTES` (default 120) by a clean-up that runs on every upload and at
startup. Asking to read a bill whose image is gone answers 409 "Upload it again". `KEEP_UPLOADS=1` keeps images for development and
evaluation runs. Every delete checks that the path is inside the upload folder, so a bad database value cannot delete other files.
`DELETE /history/{bill_id}` and `DELETE /history` delete a bill (or all of the session's bills) with their findings, warnings and any
image; they are scoped to the caller's session, answer 400 without a session header, and a bill in another session is a 404. The
History page has "Delete this bill" and "Delete all my data" with a confirmation, and after deleting everything the browser starts
a new session id. What is and is not saved, stated plainly on the upload and history pages: the photo is sent to Google's Gemini service to
be read and is deleted from our server once read; the values read from the bill (amounts, units, dates, meter readings) and the
results ARE saved in the history until the user deletes them. The extraction prompt already tells the model to leave out names and
account identifiers, but that is the model following an instruction, so the app does not claim personal details are never stored. Redacted demo
mode is a header toggle that blurs the file name, issue and due dates and meter readings on screen so a live demo with a real bill does
not show them; it changes only what is displayed, not what is stored. The test suite now uploads to a temporary folder (it used to
leave a fake file in `data/uploads` on every run). Not done: encryption at rest, and a retention limit for the saved values.

## 2026-12-11: Free-tier guards, a per-session reading cache, and a deployment recipe (SCRUM-47)
The free model quota is shared by every visitor, and only a per-minute counter protected it. Three additions, all in memory
and per process (so they reset on restart and the backend must run as one process): (1) a daily limit on model calls,
`GEMINI_RPD` (default 450, a margin under the 500 a day the free tier of the default model allows; 0 turns it off), which
fails with a plain "daily rate limit" message the pipeline reports as 429; (2) a per-session limit, `SESSION_READS_PER_HOUR`
(default 20), on how many bills one browser session can have read, so one person cannot use up the quota for everyone, answered
with 429 and the wait time before any model call is made; (3) a cache of readings keyed by session, image content hash,
prompt version and model, kept 30 minutes, so uploading the same bill again (a retry, a demo rehearsal) costs no model call and
does not count toward the limit. The cache is per session on purpose: another session uploading the same image never gets this
session's reading, and "Delete all my data" clears the session's cache entries and read count. The cache returns copies, so
edits cannot leak back into it, and a failed reading is never cached. Secrets: the key is only read from the environment,
`/health/ready` reports whether it is set but never its value (`/health` is unchanged, a test pins its exact output), a
test fails if a key-like value or `.env` is committed, and the server logs a warning at startup if the key is missing.
`FRONTEND_ORIGIN` accepts several origins and `DATABASE_PATH` moves the history file to a mounted volume, because mounting a
volume over `data/` would hide the tariff files. A `Dockerfile` builds the backend (CPU-only torch, the embedding model downloaded
at build time, a non-root user); `docs/deployment.md` is the runbook for both parts. Honest status: the image was built and run
locally, but nothing is deployed, because that needs a hosting account and a choice of host that only the team can make. Not done: a shared
limit across several server processes (needs a database or Redis), and encryption of the history file.

## 2026-12-11: One evaluation harness for the golden and seeded sets, and the two bugs it found (SCRUM-43)
`tests/eval/run_full_eval.py` runs the same grounding and guardrails steps the app runs and writes `docs/eval/<date>-full-eval.md`:
precision and recall of discrepancy detection, citation validity, uncited findings, false-accusation rate, accusatory wording, and (with
`--extract`, which uses the real model on the 15 sample images) extraction field accuracy. It is offline by default so it can be repeated;
`--model-phrasing` uses the real model for finding wording. The seeded set is synthetic and is labelled so in the report: six base bills
(K-Electric, IESCO and LESCO, protected and unprotected) whose clean charges are the engine's own output, with one charge changed by +Rs. 50,
+Rs. 500 or -Rs. 500, plus a clean copy of each as the false-accusation control. That tests whether a known change is found, not whether the
engine is right about a real bill; for real bills the report only scores extraction against the hand labels and lists any finding for review by
hand, because we do not know whether a real bill contains a billing error. Recall is counted over the charges the app can cite (energy, fixed
charge, quarterly adjustment, GST); electricity duty is scored separately because it has no published clause to cite and so is never shown.
Citation validity is re-checked independently of the guardrails module against the tariff index: the clause exists, the quoted text equals the
indexed text exactly, the link matches, and the clause is in force in the bill's month. Result of the run on 2026-12-11 (real model for extraction):
precision 100% (72/72), recall 100% (72/72), citation validity 100% (84/84), 0 uncited findings, 0 false accusations on clean bills, extraction
field accuracy 96.4% (217/225), and 3 of 15 real bills checked against a tariff (the rest skipped with a reason). Two real bugs were found by
the first runs and fixed with tests: (1) the guardrails rejected any finding with a negative expected amount unless the charge name contained "qta",
but K-Electric's quarterly adjustment is a credit printed as "Uniform Quarterly Adjustment", so an error on that line was never shown (recall on it was
67%); the rule now uses the same name matching as the comparison. (2) The SNGPL company-name pattern needed the singular "pipeline", so the name as
printed and as the model reads it ("Sui Northern Gas Pipelines Limited") matched nothing, and SNGPL gas bills got no complaint contact (SCRUM-40); it now
matches "Sui Northern Gas". Observations, not fixed: three clause ids per company are shared by several table rows (12 chunks share `KE-2.1-A-1a(01)`), so
a clause id alone does not identify a row, and the quoted text is what makes a citation exact; and the extraction misreads of HAZECO's name (an
unsupported company) are counted as wrong in the provider score.

## 2026-12-11: Prompt regression tests per agent, and the final prompt versions (SCRUM-45)
`tests/prompt/` now has fixtures and offline tests for each agent, run with the normal `pytest` (no network, no key). Extraction: the model is
replaced by fixtures that are real hand-labelled bills (a clean IESCO bill, a K-Electric bill with its header cut off, an SNGPL gas bill), and the tests pin
what is sent (the prompt text and the image, never the file name), that the reading comes back unchanged with its prompt version, that values the bill does not
show stay empty, one retry on an invalid reply and a clear error after two, and that the pipeline handles each kind of bill sensibly. Grounding: the model gets the
prompt plus exactly the verified facts, its sentence is used as written, an empty or failed reply gives the plain fallback sentence, a charge name that reads like an
instruction appears once, on the labelled "Charge:" line after the rules, and accusatory wording from the model is replaced by the guardrails before it can be shown.
Letter: the tone tests from SCRUM-39. `test_prompt_versions.py` fails if a prompt file has no changelog row (or the reverse), a row has no Jira key, a newer version file exists
than the one the code loads, the "Final versions (Sprint 4)" table in `prompts/CHANGELOG.md` differs from the code, a released version was edited, or a safety rule
(no guessing, no personal identifiers, non-accusatory, no threats, no digits) disappeared from a final prompt. Final versions: extraction v2, grounding v1, letter v2.
`tests/prompt/test_live_prompts.py` runs the same bills against the real model, only when `RUN_LIVE_PROMPT_TESTS=1` (it spends model calls); on 2026-12-11 four of its five checks
passed (numbers read correctly on two clear bills, missing values stay empty on the cropped bill, consumer status is never guessed, no personal identifiers). The fifth is a known
limitation, recorded as an expected failure: extraction prompt v2 does not make the real model set `document_incomplete` on `k-electric_002`. The user is still protected, because the pipeline skips
that bill when its tariff code and load are empty, but the flag is not reliable; fixing it needs a new prompt version (v3) with its own evaluation, which was not started because the
versions are now tagged final.

## 2026-12-11: UI polish: a history chart, shared states, and a real-browser check (SCRUM-46)
The History page now shows a bar chart of the session's bills by billing month, switchable between units used and the amount payable by the due date.
It is plain SVG (no chart library, nothing added to the bundle), is drawn at the width it is shown at so its text stays readable on a phone, uses two-line
month labels so they do not overlap, and has an accessible text summary. A bill with no billing month, or with no value for the chosen measure, is left out
and the chart says how many were left out, rather than implying data the bill did not have; with fewer than two usable bills it shows an empty-state message
instead of a one-bar chart. Loading and error states: the History page says "Loading your bills" and, when the server cannot be reached, shows a plain
message with a "Try again" button; a fetch that fails before any response (server down, no connection) used to surface as the browser's "Failed to fetch" and now
reads "Could not reach the BillWakeel server. Check your connection and try again in a moment." (one `apiFetch` wrapper shared by every API call). Responsive:
secondary buttons (Delete, Demo mode) now share one themed style with 44 px touch targets instead of browser-default grey, the three figures of a bill stay side by
side on a phone instead of stacking, and the letter panel was restyled (dark text box, readable radio group, a button that no longer crowds the label). Checked in a real
browser (Playwright with Chromium, installed outside the repository, not added as a dependency) at 390 px and 1280 px: no sideways overflow on Home, Upload or History, and no
console errors. The same browser ran the whole flow against the real backend with only the model-reading call stubbed: upload, save, the four steps, the letter panel (tone
choice, edit, changing tone keeps the edits, redraft asks first and Cancel keeps them), history, delete, the unreachable-server message and recovery, and demo mode blurring the
file name: all passed. Not done: an automated browser test in the repository (it needs a browser dependency the team has not agreed to), dark/light theming (the app is dark only
by design), and the water and gas screens.

## 2026-12-11: A scripted, rehearsed demo with a seeded account and a recording (SCRUM-49)
The demo is written down in `docs/demo_script.md` (story, timings, what to say, a table of what to do when something fails, and honest answers to the questions we expect), and
it is also a program: `docs/demo/record_demo.mjs` plays the same steps in a real browser, records a video and checks each step (it reads three real bills with the model, shows a clean bill, a bill with
a seeded GST error and its dispute letter in two tones, the bills the app refuses with their reasons, and the history chart), so a rehearsal that breaks is visible instead of
discovered on the day. Two rehearsals on 2026-12-11 each passed all 11 checks. The "seeded demo account" is `scripts/seed_demo.py`: six months of history, sent through the normal API, built
from a real IESCO bill with the month, units and amount changed so the chart has a trend; it is synthetic and the script says so. To make a seeded error possible in the live UI the correction
form gained a consumer-status selector (it is only ever filled from the bill; the hint says to set it only if the bill prints it), because without it charges that depend on the status are never checked
and no finding can appear. While preparing the demo we checked the real IESCO bills with the status set to unprotected: all three come back with no findings, but only two of them (iesco_001, iesco_002) print itemised
charges, so only on those two do energy, duty and GST match the printed amounts (iesco_003 prints summary totals only, so nothing is compared; corrected 2026-12-11, see the lesco_003 entry); with the wrong status (protected) the same bill produces findings, which is why the hint matters. Recordings are not committed (6 to 9 MB each) and Playwright is not a project dependency: the
script's header says how to install it outside the repository. Not done: the rehearsal on a deployed copy (nothing is deployed), and re-recording after the final merge so the video shows the last screens.

## 2026-12-11: A page that is not the front of a bill gets its own message (SCRUM-46, found with a new LESCO bill)
A real LESCO bill photographed front and back (November 2026, with the customer's personal details visible, so the images were not added to the repository) showed two things. The front
read correctly (every printed value matched, the status "protected" was read, and none of the personal details appeared in any extracted field) and the app said what it could not check:
the bill prints only three summary lines (Total Electricity Charges 572.41, Taxes 106.59, Current Bill 679), none of which is a charge the app calculates, so they were listed as not checked and
the app warned that the lines do not reconcile with the printed total; the recalculated total for a 2 kW protected household with zero units is Rs. 472 (fixed charge 400 plus GST 72, which equals the
472 the bill's own history table prints for earlier zero-unit months), while this month's bill is Rs. 679, a gap of Rs. 207 that the printed lines do not explain. That is reported as an unexplained gap, not
as a finding, because there is no cited clause to put against it. The back page (an advertisement, time-of-use hours and instructions) was read as utility "unknown", incomplete, and skipped, but the message said "Only
electricity bills can currently be checked", which is wrong for a page of an electricity bill. When the reader finds no bill on the page the pipeline now says "This does not look like the side of a bill that
shows the charges ... Please upload the front of the bill" (a flat, well-lit photo or the PDF), and shows no findings.

## 2026-12-11: lesco_003 added as a sample, and what "checked" means for a real bill (SCRUM-43)
`data/samples/lesco_003` is a real LESCO bill for November 2026 (household A-1(a), protected, 2 kW, zero units, Rs. 679), supplied by the team with the customer's personal details visible. The image was
redacted before it entered the repository: reference number, transformer, consumer ID, feeder, sub-division, name and address, meter number, all three QR codes, the barcode and its text, the bill number, the IDs in the bank
strip and the meter reader's photo (with the reader's name and GPS line) are covered by opaque boxes, the photo was re-saved as a new JPEG with no metadata, and it keeps its original sideways orientation as a real-world case. The
unredacted zip stays outside the repository. The hand-labelled values follow the README rules (summary lines labelled as the charges, 572.41 + 106.59 = 679). The model reads the redacted image correctly on all 15 scored fields. Looking at the full
set with the new sample showed that "ran through the tariff check" overstates the evidence: 4 of 16 real bills run through it, but a bill that prints only summary totals (iesco_003 and lesco_003) has no charge the app can compare, so "no
findings" there means nothing was compared. Only iesco_001 and iesco_002 have charges compared (5 of 9 printed lines each), and both match once the consumer status is set. The evaluation report now has a "Charges compared" column and says this in words.
lesco_003 is also the clearest unexplained-gap case: the engine's Rs. 472 (fixed charge 400 plus GST 72) matches the 472 the bill's own history prints for earlier zero-unit months, but this month's bill is Rs. 679, and the bill does not print what makes up the
extra Rs. 207, so the app reports the gap and makes no claim about it.

## 2026-12-11: Gas and water are out of scope (SCRUM-35, SCRUM-50)
The team decided on 2026-12-11 not to build gas support (SCRUM-35) or the water pilot (SCRUM-50). Gas bills (SNGPL, SSGC) are still read by the extraction agent, and a gas bill is skipped with "Only electricity bills can currently be checked";
the four SNGPL samples stay in the golden set as the "unsupported utility" case, and the complaint contacts for SNGPL and SSGC stay (they help a user whose bill we cannot check). No tariff data, engine support or screens are planned for either
utility. Water has no sample bill. This is a scope decision, not a failure of the stories: both Jira issues carry a comment saying so and are not part of Sprint 4.

## 2026-12-11: No further distribution companies (SCRUM-36, now SCRUM-52)
The team decided on 2026-12-11 not to add the remaining distribution companies. Electricity checking stays limited to K-Electric, IESCO and LESCO. A bill from any other company (GEPCO, FESCO, MEPCO, PESCO, HESCO, SEPCO, QESCO,
TESCO and the HAZECO bills in the golden set) is read and then skipped with "The electricity provider is missing or unsupported"; it is never compared with another company's tariff. The reasons: the tariff rates are uniform across
the ex-WAPDA companies under SRO 279, but electricity duty is provincial and its rules for Sindh, Khyber Pakhtunkhwa and Balochistan were not verified, each company needs its own cited source text for the clause index, and there are no real
bills from these companies to test against (the Punjab ones could have been added with synthetic bills only). Adding one later means: a tariff source file per company, a clause extract with its own clause ids, the provider name patterns, the
duty rule for its province, and at least one real bill. The README and the roadmap say electricity is limited to the three companies.

SCRUM-36 was deleted from Jira by mistake on 2026-12-11, and Jira cannot undo a deletion. It was re-created with the same text, 3 story points, labels and assignee as SCRUM-52, with the descoped comment. Commits and decision entries that name SCRUM-36 mean this story.

## 2026-12-13: Low bills and sharp drops are flagged, with solar and kunda named as possible reasons (SCRUM-37)
Two warnings were added to the Anomaly Agent. `low_bill`: an electricity bill charging under Rs 10 per unit (50 units or
more, lifeline households excluded); the real sample bills run from about Rs 14 to Rs 70. `consumption_drop`: units at most
half the recent median and at least 50 lower, unless the same month last year was similar. Both name solar panels and an
unauthorised connection (kunda) as possible reasons, and the existing consumption spike now says a kunda on the user's own
line is one possible reason. A bill cannot prove any of these, so the wording stays "possible reason" and nothing reaches
the dispute letter. A kunda user's bill matches the units their meter recorded, so it can only show as a drop against
history. Thresholds are provisional: no real solar or kunda bill has been tested.
