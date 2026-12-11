"""SCRUM-31 acceptance test: agent compares bill to engine output; every
finding has a verifiable clause; uncited findings are dropped; zero
uncited on a seeded-error sample.

The seeded-error bill is K-Electric, A-1(a) protected, 145 units,
2 kW sanctioned load — real tariff numbers (checked directly against
`calculate_bill`), with exactly one charge (GST) deliberately inflated by
Rs. 500. Every other charge matches the engine exactly, so a false
positive on those would be a real bug, not noise.

Numbers recomputed 2026-11-25 after adding the real Quarterly Tariff
Adjustment (QTA) to the K-Electric tariff JSON (SCRUM-31, sourced from the
official Gazette SRO — see data/tariffs/raw/sources.md S07): the QTA now
changes energy+fixed+adjustments, which GST is a percentage of, so GST's
expected value moved from 403.10 to 355.70.

Recomputed 2026-12-11 when K-Electric's electricity duty base changed from
"energy only" to "variable charges" (energy + quarterly adjustment + surcharges),
as K-Electric's tariff page says and the real bill k-electric_001 prints. Duty
is part of GST's base, so GST's clean value moved from 355.70 to 354.92 and the
clean duty from 24.59 to 20.27. These are seeded-error tests: the clean values
come from the engine on purpose, so a finding on them would be a bug.
"""

import pytest

from agents.grounding import TOLERANCE_PKR, ground_bill
from models.bill import BillExtraction, ChargeLine
from services.gemini import GeminiError
from services.tariff_engine import (
    calculate_bill,
    load_tariff_schedules,
    select_tariff,
)
from models.tariff import TariffCalculationInput

TARIFFS_DIR = "data/tariffs/structured/k-electric"


@pytest.fixture
def ke_a1a_calculation():
    schedules = load_tariff_schedules(TARIFFS_DIR)
    calc_input = TariffCalculationInput(
        disco="K-Electric",
        tariff_code="A-1(a)",
        monthly_units=145,
        sanctioned_load_kw=2.0,
        consumer_status="protected",
        billing_month="2026-07",  # inside the QTA's Jun-Aug 2026 window
    )
    tariff = select_tariff(schedules, calc_input)
    return calculate_bill(tariff, calc_input)


@pytest.fixture(autouse=True)
def no_network_gemini(monkeypatch):
    """Force the deterministic fallback phrasing (agents/grounding.py's
    own except-GeminiError path) instead of a real network call — same
    as running with no GOOGLE_API_KEY configured."""

    def _raise(*args, **kwargs):
        raise GeminiError("no network in unit tests")

    monkeypatch.setattr("agents.grounding.get_llm", _raise)


EXACT_GST_PKR = 354.92
EXACT_QTA_PKR = -287.93


def _clean_extraction(gst_amount_pkr: float = EXACT_GST_PKR, qta_amount_pkr: float = EXACT_QTA_PKR) -> BillExtraction:
    return BillExtraction(
        utility="electricity",
        provider="K-Electric",
        tariff_category="A-1a(01)",
        sanctioned_load_kw=2.0,
        units_consumed=145,
        charges=[
            ChargeLine(name="Cost of electricity", amount_pkr=1639.45),
            ChargeLine(name="Fixed charges", amount_pkr=600.0),
            ChargeLine(name="Electricity duty", amount_pkr=20.27),
            ChargeLine(name="GST", amount_pkr=gst_amount_pkr),
            ChargeLine(name="Qtr tariff adjustment", amount_pkr=qta_amount_pkr),
            # Still no engine counterpart (FCA/FPA changes monthly, no
            # single rate exists to model it against) — must never
            # produce a finding.
            ChargeLine(name="Fuel price adjustment", amount_pkr=71.0),
        ],
        total_payable_by_due_date=2485.0,
        total_payable_after_due_date=2586.0,
    )


def test_clean_bill_produces_no_findings(ke_a1a_calculation):
    extraction = _clean_extraction()  # exact engine values

    response = ground_bill("bill-1", extraction, ke_a1a_calculation)

    assert response.findings == []
    assert response.recalculated_total_pkr == ke_a1a_calculation.total_pkr


def test_seeded_gst_error_is_caught_with_a_real_citation(ke_a1a_calculation):
    extraction = _clean_extraction(gst_amount_pkr=EXACT_GST_PKR + 500)  # seeded error

    response = ground_bill("bill-1", extraction, ke_a1a_calculation)

    assert len(response.findings) == 1
    finding = response.findings[0]
    assert finding.charge_name == "GST"
    assert finding.billed_amount_pkr == pytest.approx(EXACT_GST_PKR + 500)
    assert finding.expected_amount_pkr == pytest.approx(EXACT_GST_PKR)
    assert finding.difference_pkr == pytest.approx(500.0)
    assert finding.clause_id.startswith("KE-")
    assert finding.clause_text  # a real retrieved clause, not empty
    assert finding.explanation  # phrased (here: the deterministic fallback)
    assert finding.source_url.endswith("SRO179-2023.pdf")  # not the tariff SRO
    assert finding.confidence in {"high", "medium", "low"}


def test_seeded_qta_error_is_caught_with_a_real_citation(ke_a1a_calculation):
    # QTA (sourced from the official Gazette SRO, SCRUM-31 2026-11-25) is
    # now a real engine component — a bill using the wrong quarter's rate
    # must be caught the same way a wrong GST would be.
    extraction = _clean_extraction(qta_amount_pkr=EXACT_QTA_PKR + 100)  # seeded error

    response = ground_bill("bill-1", extraction, ke_a1a_calculation)

    matches = [f for f in response.findings if f.charge_name == "Qtr tariff adjustment"]
    assert len(matches) == 1
    finding = matches[0]
    assert finding.expected_amount_pkr == pytest.approx(EXACT_QTA_PKR)
    assert finding.difference_pkr == pytest.approx(100.0)
    assert finding.clause_text


def test_small_difference_within_tolerance_is_not_a_finding(ke_a1a_calculation):
    extraction = _clean_extraction(gst_amount_pkr=EXACT_GST_PKR + TOLERANCE_PKR / 2)

    response = ground_bill("bill-1", extraction, ke_a1a_calculation)

    assert response.findings == []


def test_unmatched_charge_lines_are_never_flagged(ke_a1a_calculation):
    # Fuel price adjustment still has no engine counterpart (it changes
    # monthly; there's no single rate to record) even though its billed
    # amount (71.0) differs wildly from zero — the agent must not invent
    # an expected amount to compare it to.
    extraction = _clean_extraction()

    response = ground_bill("bill-1", extraction, ke_a1a_calculation)

    assert all(f.charge_name != "Fuel price adjustment" for f in response.findings)


def test_weak_citation_drops_the_finding_even_past_tolerance(ke_a1a_calculation, monkeypatch):
    from services.tariff_retrieval import ChunkResult, TariffChunk

    weak_chunk = TariffChunk(
        disco="KE", clause_id="KE-0", heading="unrelated", text="unrelated text",
        source_file="data/tariffs/raw/k-electric/tariff_extract_2026.md",
    )
    monkeypatch.setattr(
        "agents.grounding.retrieve",
        lambda query, disco, top_k=3, **filters: [ChunkResult(chunk=weak_chunk, score=0.05)],
    )

    # no exact row for this charge, so similarity is the only evidence
    monkeypatch.setattr("agents.grounding._citation_filter", lambda *args: {})

    extraction = _clean_extraction(gst_amount_pkr=EXACT_GST_PKR + 500)
    response = ground_bill("bill-1", extraction, ke_a1a_calculation)

    assert response.findings == []


def test_finding_is_dropped_when_no_row_matches_exactly(ke_a1a_calculation, monkeypatch):
    monkeypatch.setattr("agents.grounding.retrieve", lambda *args, **kwargs: [])

    extraction = _clean_extraction(gst_amount_pkr=EXACT_GST_PKR + 500)
    response = ground_bill("bill-1", extraction, ke_a1a_calculation)

    assert response.findings == []


def test_tax_clause_without_its_own_source_is_dropped(ke_a1a_calculation, monkeypatch):
    from services.tariff_retrieval import ChunkResult, TariffChunk

    guide_row = TariffChunk(
        disco="KE", clause_id="KE-3-6", heading="GST", text="GST is 18%",
        source_file="data/tariffs/raw/k-electric/tariff_extract_2026.md",
        row_label="General Sales Tax (GST)",
    )
    monkeypatch.setattr(
        "agents.grounding.retrieve",
        lambda *args, **kwargs: [ChunkResult(chunk=guide_row, score=0.9)],
    )

    extraction = _clean_extraction(gst_amount_pkr=EXACT_GST_PKR + 500)

    assert ground_bill("bill-1", extraction, ke_a1a_calculation).findings == []


# --- E3: one component printed on several lines (Sprint 3) -----------------
# K-Electric bill k-electric_002 prints "Uniform Quarterly Adjustment" twice
# (0.18 and 5.42). The split amounts here add up to the same QTA as above.

def _split_qta_extraction(first: float, second: float) -> BillExtraction:
    extraction = _clean_extraction()
    charges = [c for c in extraction.charges if c.name != "Qtr tariff adjustment"]
    charges += [
        ChargeLine(name="Qtr tariff adjustment", amount_pkr=first),
        ChargeLine(name="Qtr tariff adjustment", amount_pkr=second),
    ]
    return extraction.model_copy(update={"charges": charges})


def test_split_component_with_correct_sum_is_not_a_finding(ke_a1a_calculation):
    extraction = _split_qta_extraction(-200.00, EXACT_QTA_PKR + 200.00)

    response = ground_bill("bill-1", extraction, ke_a1a_calculation)

    assert response.findings == []


def test_split_component_with_wrong_sum_is_one_finding_on_the_sum(ke_a1a_calculation):
    extraction = _split_qta_extraction(-200.00, EXACT_QTA_PKR + 300.00)  # sum is 100 too high

    response = ground_bill("bill-1", extraction, ke_a1a_calculation)

    assert len(response.findings) == 1
    finding = response.findings[0]
    assert finding.charge_name == "Qtr tariff adjustment + Qtr tariff adjustment"
    assert finding.billed_amount_pkr == pytest.approx(EXACT_QTA_PKR + 100)
    assert finding.expected_amount_pkr == pytest.approx(EXACT_QTA_PKR)
    assert finding.difference_pkr == pytest.approx(100.0)


# --- Lines the app cannot check are named, never silently skipped ----------

def test_unmodelled_lines_are_listed_as_not_checked(ke_a1a_calculation):
    response = ground_bill("bill-1", _clean_extraction(), ke_a1a_calculation)

    not_checked = [w for w in response.warnings if "were not checked" in w]
    assert len(not_checked) == 1
    assert "Fuel price adjustment" in not_checked[0]
    assert "GST," not in not_checked[0] and "Fixed charges" not in not_checked[0]


def test_summary_only_bill_says_nothing_was_checked(ke_a1a_calculation):
    # The summary lines printed on sample iesco_003.
    extraction = _clean_extraction().model_copy(update={"charges": [
        ChargeLine(name="Total Electricity Charges", amount_pkr=6086.0),
        ChargeLine(name="Subsidies", amount_pkr=-855.0),
        ChargeLine(name="Taxes", amount_pkr=1021.0),
        ChargeLine(name="Total FPA", amount_pkr=307.0),
    ]})

    response = ground_bill("bill-1", extraction, ke_a1a_calculation)

    assert response.findings == []
    assert any(
        "Total Electricity Charges, Subsidies, Taxes, Total FPA" in w for w in response.warnings
    )


def test_difference_without_a_citation_is_reported_not_hidden(ke_a1a_calculation, monkeypatch):
    monkeypatch.setattr("agents.grounding.retrieve", lambda *a, **k: [])
    extraction = _clean_extraction(gst_amount_pkr=EXACT_GST_PKR + 500)

    response = ground_bill("bill-1", extraction, ke_a1a_calculation)

    assert response.findings == []
    assert any(w.startswith("GST differs") for w in response.warnings)
