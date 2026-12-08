"""E8: K-Electric charge names, as printed on samples k-electric_001 and
k-electric_002, map to the engine's components; lookalikes do not."""

import json
from pathlib import Path

import pytest

from agents import grounding
from services.findings_service import load_all_tariff_schedules
from models.bill import BillExtraction
from services.bill_to_tariff import build_calculation_input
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


@pytest.mark.xfail(
    reason="E2 (SCRUM-44): issued 8 Jan 2026, before SRO 279 (12 Feb 2026) set the "
    "Rs. 200/kW protected fixed charge; the bill says the rebasing will be adjusted "
    "later. Its GST (161.03) has no fixed charge in its base, so a finding is false.",
    strict=True,
)
def test_bill_issued_before_the_tariff_was_notified_gets_no_gst_finding():
    response = _k_electric_001()

    assert not any(f.charge_name.startswith("Sales Tax") for f in response.findings)


def test_real_split_adjustment_lines_are_one_group():
    # k-electric_002 prints the adjustment twice: 0.55 x 0.3298 and 15.45 x 0.3504.
    data = json.loads((SAMPLES / "k-electric_002.json").read_text())
    extraction = BillExtraction.model_validate(data)
    components = {"qta": ("Quarterly Tariff Adjustment (QTA)", 5.60), "energy": ("Energy charges", 0.0)}

    groups, _ = grounding._group_charge_lines(extraction.charges, components)

    assert [line.amount_pkr for line in groups["qta"]] == [0.18, 5.42]
    assert [line.name for line in groups["energy"]] == ["Variable Off Peak", "Variable Peak"]
