"""E8: K-Electric charge names, as printed on samples k-electric_001 and
k-electric_002, map to the engine's components; lookalikes do not."""

import json
from pathlib import Path

import pytest

from agents import grounding
from services.findings_service import compute_findings, load_all_tariff_schedules
from models.bill import BillExtraction
from services.bill_to_tariff import BillValueError, build_calculation_input
from services.charge_names import charge_component_key
from services.gemini import GeminiError
from services.tariff_engine import calculate_bill, select_tariff

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples"


@pytest.fixture(autouse=True)
def no_network_gemini(monkeypatch):
    def _raise(*args, **kwargs):
        raise GeminiError("no network in unit tests")

    monkeypatch.setattr("agents.grounding.get_llm", _raise)


@pytest.mark.parametrize("printed, key", [
    ("Variable Upto 100 Units (Protected)", "energy"),
    ("Variable Off Peak", "energy"),
    ("Variable Peak", "energy"),
    ("Uniform Quarterly Adjustment", "qta"),
    ("Sales Tax u/s 3(1)", "gst"),
    ("Sales Tax u/s 3(1)*", "gst"),  # the footnote mark printed on the bill
    ("Electricity Duty", "electricity_duty"),
])
def test_k_electric_names_match_their_component(printed, key):
    assert charge_component_key(printed) == key


@pytest.mark.parametrize("printed", [
    "Additional Surcharge (PHL)",
    "FCA Jan-26",
    "GST on FPA",
    "Variable Charges GST",
    "Variable FCA 100 units",
])
def test_lookalikes_stay_unmatched(printed):
    assert charge_component_key(printed) is None


def _k_electric_001(month: str = "2026-01"):
    """k-electric_001 as printed, with its code "A1-R" read as A-1(a) (E7 is
    not done yet) and the "Protected" status the energy line prints."""
    data = json.loads((SAMPLES / "k-electric_001.json").read_text())
    extraction = BillExtraction.model_validate(
        {**data, "tariff_category": "A-1a(01)", "billing_month": month}
    )
    calc_input, _ = build_calculation_input(extraction, "K-Electric", "A-1(a)")
    calc_input = calc_input.model_copy(update={"consumer_status": "protected"})
    calculation = calculate_bill(select_tariff(load_all_tariff_schedules(), calc_input), calc_input)
    return grounding.ground_bill("k-electric_001", extraction, calculation)


def test_real_k_electric_energy_and_adjustment_lines_are_checked_and_match():
    # Printed: 78 units x 10.54 = 822.12; 78 x 0.3298 = 25.72.
    response = _k_electric_001()

    flagged = {f.charge_name for f in response.findings}
    assert "Variable Upto 100 Units (Protected)" not in flagged
    assert "Uniform Quarterly Adjustment" not in flagged
    not_checked = [w for w in response.warnings if "were not checked" in w]
    assert not_checked and "Additional Surcharge (PHL)" in not_checked[0]
    assert "Sales Tax" not in not_checked[0] and "Variable" not in not_checked[0]


def _real_k_electric_001(**changes):
    data = json.loads((SAMPLES / "k-electric_001.json").read_text())
    return BillExtraction.model_validate({**data, **changes})


def _offline_grounding(monkeypatch):
    def boom(*a, **k):
        raise GeminiError("no network in unit tests")

    monkeypatch.setattr("agents.grounding.get_llm", boom)


def test_bill_issued_before_the_tariff_was_notified_is_not_checked(monkeypatch):
    # E2: k-electric_001 was issued 8 Jan 2026. SRO 279 took effect on 1 Jan but
    # was notified on 12 Feb 2026 (data/tariffs/raw/sources.md, S03), and the
    # bill says the rebasing will be adjusted later. Its GST (161.03) has no
    # fixed charge in its base, so checking it against SRO 279 gives a false finding.
    _offline_grounding(monkeypatch)
    with pytest.raises(BillValueError) as caught:
        compute_findings("k-electric_001", _real_k_electric_001())
    message = str(caught.value)
    assert "08 January 2026" in message and "12 February 2026" in message
    assert "not checked" in message


def test_the_same_bill_is_checked_once_it_is_issued_after_notification(monkeypatch):
    _offline_grounding(monkeypatch)
    response = compute_findings(
        "k-electric_001", _real_k_electric_001(issue_date="2026-02-20")
    )
    assert response.recalculated_total_pkr > 0


def test_a_bill_with_no_issue_date_is_still_checked(monkeypatch):
    # The billing month alone is not enough to say it predates the notification
    # (a January bill can be issued in February), so no issue date means no E2 skip.
    _offline_grounding(monkeypatch)
    response = compute_findings(
        "k-electric_001", _real_k_electric_001(issue_date=None)
    )
    assert response.bill_id == "k-electric_001"


def test_k_electric_duty_matches_the_real_bill_when_the_base_is_variable_charges():
    # k-electric_001 prints Electricity Duty 13.22. K-Electric's tariff page says
    # duty is 1.5% "of Variable Charges"; here that is energy 822.12 + QTA 25.72
    # + the PHL surcharge 33.54 printed on the bill (1.5% of 881.38 = 13.22).
    # Energy-only (the old base) gives 12.33.
    extraction = _real_k_electric_001(tariff_category="A-1a(01)")
    calc_input, _ = build_calculation_input(extraction, "K-Electric", "A-1(a)")
    calc_input = calc_input.model_copy(update={"consumer_status": "protected"})
    calculation = calculate_bill(
        select_tariff(load_all_tariff_schedules(), calc_input), calc_input
    )

    duty = next(t for t in calculation.taxes if t.name == "Electricity Duty")
    assert duty.amount_pkr == pytest.approx(13.22, abs=0.01)


def test_real_split_adjustment_lines_are_one_group():
    # k-electric_002 prints the adjustment twice: 0.55 x 0.3298 and 15.45 x 0.3504.
    data = json.loads((SAMPLES / "k-electric_002.json").read_text())
    extraction = BillExtraction.model_validate(data)
    components = {"qta": ("Quarterly Tariff Adjustment (QTA)", 5.60), "energy": ("Energy charges", 0.0)}

    groups, _ = grounding._group_charge_lines(extraction.charges, components)

    assert [line.amount_pkr for line in groups["qta"]] == [0.18, 5.42]
    assert [line.name for line in groups["energy"]] == ["Variable Off Peak", "Variable Peak"]
