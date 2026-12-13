"""Evaluation harness for the golden and seeded sets (SCRUM-43).

Run from the repo root:
    python tests/eval/run_full_eval.py               # offline: no model calls
    python tests/eval/run_full_eval.py --extract     # also reads the 15 sample images with the real model
    python tests/eval/run_full_eval.py --model-phrasing   # real model for the wording of findings

It measures the same code path the app runs (``agents.orchestrator``'s grounding
and guardrails steps), and writes one dated results file to docs/eval/ with:

* extraction field accuracy on the golden set (``--extract`` only),
* precision and recall of discrepancy detection on the seeded set,
* citation validity of every finding produced,
* false-accusation rate,
* what happened to each real bill, with its reason when it was not checked.

Definitions are repeated in the results file so the numbers can be read without
this script.

The seeded set is SYNTHETIC. Each base bill's clean charges are the tariff
engine's own output, then one charge is changed by a known amount. That is the
point of a seeded test (can the checker find a change we made?), but it cannot
show the engine is right about a real bill. The golden set (real bills,
hand-labelled values) is what shows that, and for those only the extraction can
be scored against ground truth; whether a real bill contains a billing error is
not known, so a finding on a real bill is listed for review by hand, not counted
as an error by this script.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(REPO_ROOT / ".env")

import run_extraction_eval as extraction_eval  # noqa: E402
from agents import grounding, letter  # noqa: E402
from agents.extraction import PROMPT_VERSION as EXTRACTION_PROMPT, ExtractionError, extract_bill  # noqa: E402
from agents.orchestrator import _grounding_step, _guardrails_step  # noqa: E402
from config import settings  # noqa: E402
from models.bill import BillExtraction, ChargeLine  # noqa: E402
from models.tariff import TariffCalculationInput  # noqa: E402
from services.charge_names import charge_component_key  # noqa: E402
from services.findings_service import load_all_tariff_schedules  # noqa: E402
from services.gemini import GeminiError  # noqa: E402
from services.guardrails import MIN_FINDING_CONFIDENCE, _normalise_provider  # noqa: E402
from services.tariff_engine import calculate_bill, select_tariff  # noqa: E402
from services.tariff_retrieval import _get_index, _resolve_disco_dir  # noqa: E402

RESULTS_DIR = REPO_ROOT / "docs" / "eval"
SAMPLES_DIR = REPO_ROOT / "data" / "samples"

ACCUSATORY = re.compile(r"\b(fraud|cheat|steal|stole|illegal|scam)\w*", re.IGNORECASE)

# Components the app checks and can cite. Duty is calculated but has no
# published clause to cite, so it can never be shown as a finding (see
# docs/decisions.md); it is scored separately.
CITABLE = ("energy", "fixed", "qta", "gst")
SEED_CHANGES_PKR = (50.0, 500.0, -500.0)

# (label, disco, tariff code, category as printed, units, load kW, consumer status, billing month)
SEEDED_BASES = [
    ("KE A-1(a) protected", "K-Electric", "A-1(a)", "A-1a(01)", 145, 2.0, "protected", "2026-07"),
    ("KE A-1(a) unprotected", "K-Electric", "A-1(a)", "A-1a(01)", 300, 3.0, "unprotected", "2026-07"),
    ("IESCO A-1(a) protected", "IESCO", "A-1(a)", "A-1a(01)", 150, 1.0, "protected", "2026-05"),
    ("IESCO A-1(a) unprotected", "IESCO", "A-1(a)", "A-1a(01)", 400, 2.0, "unprotected", "2026-05"),
    ("LESCO A-1(a) protected", "LESCO", "A-1(a)", "A-1a(01)", 180, 1.5, "protected", "2026-05"),
    ("LESCO A-1(a) unprotected", "LESCO", "A-1(a)", "A-1a(01)", 450, 3.0, "unprotected", "2026-05"),
]


# ── helpers ──────────────────────────────────────────────────────────────
def _git_commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _provider_ok(actual, expected) -> bool:
    """The model often returns the full company name where the label has the short
    one ("Islamabad Electric Supply Company" vs "IESCO"). Those are the same company
    to the app, so score them with the app's own matcher (electricity and gas
    suppliers it knows); for any other company fall back to a case-insensitive
    substring match."""
    from services.bill_to_tariff import normalize_provider

    if actual is None or expected is None:
        return actual == expected
    known = normalize_provider(expected)
    if known is not None:
        return normalize_provider(actual) == known
    return extraction_eval._provider_matches(actual, expected)


def _offline_phrasing(enabled: bool) -> None:
    """Without --model-phrasing, grounding uses its fixed neutral wording."""
    if enabled:
        return

    def _raise(*args, **kwargs):
        raise GeminiError("model phrasing is off for this run")

    grounding.get_llm = _raise


def _check(extraction: BillExtraction, bill_id: str):
    """The app's grounding then guardrails steps. Returns (findings or None, status, detail)."""
    findings, grounding_step = _grounding_step(bill_id, extraction)
    if findings is None:
        return None, grounding_step.status, grounding_step.detail
    findings, guard_step = _guardrails_step(findings, extraction)
    status = guard_step.status if guard_step.status != "ok" else grounding_step.status
    return findings, status, guard_step.detail


def _clean_bill(base) -> BillExtraction:
    label, disco, code, category, units, load, status, month = base
    schedules = load_all_tariff_schedules()
    calc_input = TariffCalculationInput(
        disco=disco, tariff_code=code, monthly_units=units, sanctioned_load_kw=load,
        consumer_status=status, billing_month=month,
    )
    calc = calculate_bill(select_tariff(schedules, calc_input), calc_input)
    charges = [ChargeLine(name="Cost of electricity", amount_pkr=calc.energy_charge_pkr)]
    if calc.fixed_charge_pkr:
        charges.append(ChargeLine(name="Fixed charges", amount_pkr=calc.fixed_charge_pkr))
    # Name the adjustment as the real bills print it ("Uniform Quarterly Adjustment" on
    # K-Electric, "Qtr tariff adjustment" on IESCO), not as the engine words it.
    adjustment_name = "Uniform Quarterly Adjustment" if disco == "K-Electric" else "Qtr tariff adjustment"
    charges += [ChargeLine(name=adjustment_name, amount_pkr=a.amount_pkr) for a in calc.adjustments]
    charges += [ChargeLine(name=t.name, amount_pkr=t.amount_pkr) for t in calc.taxes]
    return BillExtraction(
        utility="electricity", provider=disco, billing_month=month, tariff_category=category,
        sanctioned_load_kw=load, units_consumed=units, consumer_status=status, charges=charges,
    )


def _with_change(bill: BillExtraction, index: int, delta: float) -> BillExtraction:
    charges = [c.model_copy() for c in bill.charges]
    charges[index] = charges[index].model_copy(update={"amount_pkr": round(charges[index].amount_pkr + delta, 2)})
    return bill.model_copy(update={"charges": charges})


# ── citation validity ────────────────────────────────────────────────────
def citation_problem(finding, extraction: BillExtraction) -> str | None:
    """None if the finding's citation checks out against the tariff index; else why not.

    Independent of the guardrails module: it re-reads the clause from the index.
    """
    directory = _normalise_provider(extraction.provider)
    if directory is None:
        return "provider not supported"
    # A clause id is not unique (a few ids are shared by several rows of a table),
    # so a citation is valid when some chunk with that id has exactly the quoted text.
    candidates = [c for c in _get_index(_resolve_disco_dir(directory)).chunks if c.clause_id == finding.clause_id]
    if not candidates:
        return f"clause {finding.clause_id} is not in the tariff index"
    matching = [c for c in candidates if c.text == finding.clause_text]
    if not matching:
        return f"clause text for {finding.clause_id} differs from the indexed text"
    chunk = matching[0]
    if chunk.source_url and finding.source_url != chunk.source_url:
        return f"source link for {finding.clause_id} differs from the indexed link"
    if not re.match(r"^https?://", finding.source_url or ""):
        return "source link is not an http(s) address"
    month = extraction.billing_month
    if month and chunk.effective_from_month and month < chunk.effective_from_month:
        return f"clause {finding.clause_id} starts after the bill's month"
    if month and chunk.effective_to_month and month > chunk.effective_to_month:
        return f"clause {finding.clause_id} ended before the bill's month"
    if not finding.clause_text.strip():
        return "empty clause text"
    return None


# ── seeded set ───────────────────────────────────────────────────────────
def run_seeded():
    rows = []  # one dict per run
    findings_seen = []  # (finding, extraction)
    for base in SEEDED_BASES:
        clean = _clean_bill(base)
        found, status, detail = _check(clean, f"clean-{base[0]}")
        rows.append({"base": base[0], "kind": "clean", "component": None, "delta": 0.0, "line": None,
                     "status": status, "findings": [f.charge_name for f in (found.findings if found else [])]})
        for f in (found.findings if found else []):
            findings_seen.append((f, clean))
        for i, line in enumerate(clean.charges):
            component = charge_component_key(line.name)
            if component not in CITABLE + ("electricity_duty",):
                continue
            for delta in SEED_CHANGES_PKR:
                seeded = _with_change(clean, i, delta)
                found, status, detail = _check(seeded, f"seed-{base[0]}-{i}")
                names = [f.charge_name for f in (found.findings if found else [])]
                rows.append({"base": base[0], "kind": "seeded", "component": component, "delta": delta,
                             "line": line.name, "status": status, "findings": names})
                for f in (found.findings if found else []):
                    findings_seen.append((f, seeded))
    return rows, findings_seen


def detection_metrics(rows):
    """Precision and recall on the seeded set, over the CITABLE components.

    A run is a true positive when the seeded charge is flagged; every other
    finding in the same run, and every finding on a clean bill, is a false
    positive; a seeded charge that is not flagged is a false negative.
    """
    tp = fp = fn = 0
    per_component = defaultdict(lambda: [0, 0])  # component -> [flagged, total]
    for r in rows:
        if r["kind"] == "clean":
            fp += len(r["findings"])
            continue
        if r["component"] not in CITABLE:
            continue
        flagged = any(_same_charge(name, r["line"]) for name in r["findings"])
        per_component[r["component"]][1] += 1
        if flagged:
            tp += 1
            per_component[r["component"]][0] += 1
        else:
            fn += 1
        fp += sum(1 for name in r["findings"] if not _same_charge(name, r["line"]))
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    return tp, fp, fn, precision, recall, per_component


def _same_charge(finding_name: str, line_name: str) -> bool:
    parts = [p.strip().lower() for p in finding_name.split(" + ")]
    return line_name.strip().lower() in parts


# ── golden set ───────────────────────────────────────────────────────────
def run_golden(extract: bool):
    results = []
    for name, image_path, truth in extraction_eval._load_samples("all"):
        truth_ext = BillExtraction.model_validate(truth)
        found, status, detail = _check(truth_ext, f"golden-{name}")
        row = {
            "name": name, "status": status, "detail": detail,
            "findings": [(f.charge_name, f.billed_amount_pkr, f.expected_amount_pkr, f.clause_id)
                         for f in (found.findings if found else [])],
            "field_results": None, "extracted_findings": None, "extraction_error": None,
            "_truth_findings": list(found.findings) if found else [], "_truth": truth_ext,
        }
        if extract:
            try:
                result = extract_bill(str(image_path), extraction_eval._EXT_TO_CONTENT_TYPE[image_path.suffix.lower()])
            except (GeminiError, ExtractionError) as exc:
                row["extraction_error"] = str(exc)[:200]
            else:
                utility = truth.get("utility")
                got = result.extraction.model_dump(mode="json")
                row["field_results"] = {
                    field: (
                        _provider_ok(got.get(field), truth.get(field))
                        if field == "provider"
                        else extraction_eval._field_matches(field, got.get(field), truth.get(field), utility)
                    )
                    for field in extraction_eval.FIELDS_CHECKED
                }
                found2, status2, detail2 = _check(result.extraction, f"extracted-{name}")
                row["extracted_status"], row["extracted_detail"] = status2, detail2
                row["extracted_findings"] = [(f.charge_name, f.billed_amount_pkr, f.expected_amount_pkr, f.clause_id)
                                             for f in (found2.findings if found2 else [])]
                row["_extracted_findings"] = list(found2.findings) if found2 else []
                row["_extracted"] = result.extraction
        results.append(row)
    return results


# ── report ───────────────────────────────────────────────────────────────
def pct(numerator, denominator):
    return "n/a" if not denominator else f"{100 * numerator / denominator:.1f}% ({numerator}/{denominator})"


def build_report(args, seeded_rows, seeded_findings, golden):
    tp, fp, fn, precision, recall, per_component = detection_metrics(seeded_rows)
    clean_runs = [r for r in seeded_rows if r["kind"] == "clean"]
    clean_checked = [r for r in clean_runs if r["status"] == "ok"]
    clean_flagged = [r for r in clean_checked if r["findings"]]

    all_findings = list(seeded_findings)
    for g in golden:
        all_findings += [(f, g["_truth"]) for f in g["_truth_findings"]]
        all_findings += [(f, g["_extracted"]) for f in g.get("_extracted_findings", []) or []]
    problems = [(f, citation_problem(f, ext)) for f, ext in all_findings]
    invalid = [(f, why) for f, why in problems if why]
    uncited = [f for f, _ in all_findings if not f.clause_id or not f.clause_text.strip() or not f.source_url]
    below_confidence = [f for f, _ in all_findings if {"high": 3, "medium": 2, "low": 1}.get(f.confidence, 0) < MIN_FINDING_CONFIDENCE]
    accusatory = [f for f, _ in all_findings if ACCUSATORY.search(f.explanation)]

    # False accusations on bills with no seeded error: findings on clean synthetic
    # bills, and on real bills when the model-read values (not the labelled
    # values) produce a finding that the labelled values do not.
    spurious = []
    for g in golden:
        if g.get("extracted_findings") is None:
            continue
        truth_keys = {(n, c) for n, _, _, c in g["findings"]}
        for n, b, e, c in g["extracted_findings"]:
            if (n, c) not in truth_keys:
                spurious.append((g["name"], n, b, e, c))
    checked_real = [g for g in golden if g["status"] == "ok"]

    lines = [
        f"# Full evaluation — {date.today().isoformat()}",
        "",
        "## Run",
        "",
        f"- Code version: `{_git_commit()}`",
        f"- Model: {settings.gemini_model}",
        f"- Prompt versions: extraction {EXTRACTION_PROMPT}, letter {letter.PROMPT_VERSION}, grounding wording {'real model' if args.model_phrasing else 'fixed neutral wording (model phrasing off)'}",
        f"- Extraction on the golden set: {'run with the real model' if args.extract else 'NOT run in this mode (use --extract)'}",
        f"- Seeded set: {len(SEEDED_BASES)} synthetic base bills, {len(seeded_rows)} runs "
        f"({len(clean_runs)} clean, {len(seeded_rows) - len(clean_runs)} with one charge changed by Rs. {', '.join(f'{d:+.0f}' for d in SEED_CHANGES_PKR)})",
        f"- Golden set: {len(golden)} real bills in `data/samples/`",
        "",
        "## Headline numbers",
        "",
        "| Measure | Result | Target |",
        "|---|---|---|",
        f"| Detection precision (seeded set) | {pct(tp, tp + fp)} | high |",
        f"| Detection recall (seeded set, citable charges) | {pct(tp, tp + fn)} | high |",
        f"| Citation validity (all findings) | {pct(len(all_findings) - len(invalid), len(all_findings))} | 100% |",
        f"| Uncited findings | {len(uncited)} | 0 |",
        f"| False-accusation rate on clean synthetic bills | {pct(len(clean_flagged), len(clean_checked))} | 0% |",
        f"| Findings on real bills that the model-read values caused but the labelled values do not | {len(spurious) if args.extract else 'n/a (needs --extract)'} | 0 |",
        f"| Findings with accusatory wording | {len(accusatory)} | 0 |",
    ]
    if args.extract:
        total = sum(len(g["field_results"]) for g in golden if g["field_results"])
        right = sum(sum(g["field_results"].values()) for g in golden if g["field_results"])
        lines.insert(lines.index(f"| Uncited findings | {len(uncited)} | 0 |"),
                     f"| Extraction field accuracy (golden set) | {pct(right, total)} | high |")
    lines += [
        "",
        "### Definitions",
        "",
        "- **Detection precision** = true positives / (true positives + false positives). A true positive is a seeded charge that is flagged. "
        "A false positive is any other finding in the same run, or any finding on a clean bill.",
        "- **Detection recall** = true positives / (true positives + false negatives), over the charges the app can cite: "
        + ", ".join(CITABLE) + ". A false negative is a seeded change that was not flagged.",
        "- **Citation validity**: a finding is valid when its clause exists in the company's tariff index, its quoted text equals the indexed text exactly, "
        "its source link equals the indexed link, and the clause is in force in the bill's billing month. Checked independently of the guardrails module.",
        "- **False-accusation rate**: the share of bills with no seeded change (and no extraction difference) on which the app reported a finding.",
        "- The seeded bills are synthetic: their clean values are the tariff engine's own output. This measures whether a known change is found, not whether the engine is right about a real bill.",
        "",
        "## Seeded set: recall by charge",
        "",
        "| Charge | Flagged | Recall |",
        "|---|---|---|",
    ]
    for component in CITABLE:
        flagged, total = per_component[component]
        lines.append(f"| {component} | {flagged}/{total} | {pct(flagged, total)} |")
    duty_rows = [r for r in seeded_rows if r["component"] == "electricity_duty"]
    duty_flagged = sum(1 for r in duty_rows if any(_same_charge(n, r["line"]) for n in r["findings"]))
    lines += [
        "",
        f"Electricity duty (not counted above): {duty_flagged}/{len(duty_rows)} flagged. This is by design: duty is calculated, "
        "but there is no published clause to cite for it, and a difference with no citation is never shown as a finding.",
        "",
    ]
    skipped = [r for r in seeded_rows if r["status"] != "ok"]
    lines.append(f"Seeded runs that were not checked at all: {len(skipped)}." + (" " + "; ".join(sorted({f"{r['base']} ({r['status']})" for r in skipped})) if skipped else ""))
    missed = [r for r in seeded_rows if r["kind"] == "seeded" and r["component"] in CITABLE and not any(_same_charge(n, r["line"]) for n in r["findings"])]
    wrong = [r for r in seeded_rows if r["kind"] == "seeded" and r["component"] in CITABLE and any(not _same_charge(n, r["line"]) for n in r["findings"])]
    lines += ["", "### Missed seeded changes (false negatives)", ""]
    lines += [f"- {r['base']}: {r['line']} {r['delta']:+.0f} (status {r['status']}; findings: {r['findings'] or 'none'})" for r in missed] or ["- none"]
    lines += ["", "### Extra findings in seeded runs (false positives)", ""]
    lines += [f"- {r['base']}: {r['line']} {r['delta']:+.0f} also flagged {[n for n in r['findings'] if not _same_charge(n, r['line'])]}" for r in wrong] or ["- none"]
    lines += [f"- clean bill {r['base']}: flagged {r['findings']}" for r in clean_flagged]

    lines += ["", "### Citation problems", ""]
    lines += [f"- {f.charge_name} ({f.clause_id}): {why}" for f, why in invalid] or ["- none"]

    lines += ["", "## Golden set (real bills)", ""]
    if args.extract:
        lines += ["### Extraction accuracy by field", "",
                  "Provider is scored with the app's own company matcher (a full company name counts as the short label); other fields use the rules in `run_extraction_eval.py`.",
                  "", "| Field | Correct |", "|---|---|"]
        for field in extraction_eval.FIELDS_CHECKED:
            vals = [g["field_results"][field] for g in golden if g["field_results"]]
            lines.append(f"| {field} | {pct(sum(vals), len(vals))} |")
        lines.append("")
        errored = [g for g in golden if g["extraction_error"]]
        lines += [f"- {g['name']}: extraction failed: {g['extraction_error']}" for g in errored]
        lines.append("")
    lines += [
        f"Ran through the tariff check: {len(checked_real)} of {len(golden)} real bills (labelled values); the rest are skipped with a reason, below. "
        "\"Charges compared\" is how many of the bill's printed lines matched a charge the app calculates: a bill that prints only summary totals "
        "runs through the check but has nothing to compare, so \"no findings\" on it means nothing was compared, not that the bill is right.",
        "",
        "| Bill | Result | Charges compared | Findings (labelled values) | Findings (model-read values) |",
        "|---|---|---|---|---|",
    ]
    for g in golden:
        result = g["status"] if g["status"] == "ok" else f"{g['status']}: {g['detail']}"
        ef = "not run" if g.get("extracted_findings") is None else (", ".join(f"{n} ({c})" for n, _, _, c in g["extracted_findings"]) or "none")
        tf = ", ".join(f"{n} ({c})" for n, _, _, c in g["findings"]) or "none"
        compared = "-" if g["status"] != "ok" else f"{sum(1 for c in g['_truth'].charges if charge_component_key(c.name))} of {len(g['_truth'].charges)}"
        lines.append(f"| {g['name']} | {str(result)[:120].replace('|', '/')} | {compared} | {tf} | {ef} |")
    if spurious:
        lines += ["", "### Findings caused only by how the model read the bill", ""]
        lines += [f"- {n}: {c} billed {b}, expected {e} ({cl})" for n, c, b, e, cl in spurious]
    lines += [
        "",
        "Any finding on a real bill must be checked by hand against the printed bill before it is called an error; "
        "this script does not know whether a real bill is correct.",
        "",
    ]
    return "\n".join(lines), {
        "tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall,
        "invalid_citations": len(invalid), "uncited": len(uncited), "accusatory": len(accusatory),
        "below_confidence": len(below_confidence), "clean_flagged": len(clean_flagged),
    }


def main():
    parser = argparse.ArgumentParser(description="Run the full evaluation (golden and seeded sets).")
    parser.add_argument("--extract", action="store_true", help="read the golden-set images with the real model")
    parser.add_argument("--model-phrasing", action="store_true", help="use the real model for finding wording")
    args = parser.parse_args()

    _offline_phrasing(args.model_phrasing)
    print("Seeded set ...", flush=True)
    seeded_rows, seeded_findings = run_seeded()
    print(f"  {len(seeded_rows)} runs", flush=True)
    print("Golden set ...", flush=True)
    golden = run_golden(args.extract)
    report, summary = build_report(args, seeded_rows, seeded_findings, golden)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / f"{date.today().isoformat()}-full-eval.md"
    path.write_text(report, encoding="utf-8")
    print(f"\nprecision {summary['precision']}, recall {summary['recall']} "
          f"(tp {summary['tp']}, fp {summary['fp']}, fn {summary['fn']}); "
          f"invalid citations {summary['invalid_citations']}, uncited {summary['uncited']}, accusatory {summary['accusatory']}")
    print(f"Saved {path.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
