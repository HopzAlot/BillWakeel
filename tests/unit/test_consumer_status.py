"""SCRUM-51: consumer_status read by extraction is used instead of withholding checks."""

import json
from pathlib import Path

import pytest

from agents import extraction as extraction_agent
from agents import grounding
from models.bill import BillExtraction
from services.bill_to_tariff import (
    build_calculation_input,
    normalize_disco,
    normalize_tariff_code,
    withhold_status_dependent_checks,
)
from services.findings_service import load_all_tariff_schedules
from services.tariff_engine import calculate_bill, select_tariff

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples"


def _a1a_bill(units, status=None):
    return BillExtraction(
        provider="K-Electric", tariff_category="A-1a(01)",
        sanctioned_load_kw=2.0, units_consumed=units, consumer_status=status,
    )


@pytest.mark.parametrize("status", ["lifeline", "protected", "unprotected"])
def test_extracted_status_is_passed_to_the_engine(status):
    calc_input, _ = build_calculation_input(_a1a_bill(80, status), "K-Electric", "A-1(a)")
    assert calc_input.consumer_status == status


@pytest.mark.parametrize("units, status", [(80, "lifeline"), (150, "protected"), (323, "unprotected")])
def test_known_status_withholds_nothing(units, status):
    calc_input, _ = build_calculation_input(_a1a_bill(units, status), "K-Electric", "A-1(a)")
    out, warnings, unverifiable = withhold_status_dependent_checks(calc_input)

    assert out.consumer_status == status
    assert warnings == []
    assert unverifiable == frozenset()


def test_missing_status_still_withholds_and_never_guesses_in_the_extraction():
    extraction = _a1a_bill(150)
    calc_input, _ = build_calculation_input(extraction, "K-Electric", "A-1(a)")
    _, warnings, unverifiable = withhold_status_dependent_checks(calc_input)

    assert extraction.consumer_status is None
    assert {"energy", "fixed", "gst", "electricity_duty"} <= unverifiable
    assert "were not checked" in warnings[0]


@pytest.mark.parametrize("sample", ["iesco_001", "iesco_002"])
def test_real_unprotected_bills_are_fully_checked_with_no_findings(sample):
    data = json.loads((SAMPLES / f"{sample}.json").read_text())
    extraction = BillExtraction.model_validate(data).model_copy(
        update={"consumer_status": "unprotected"}
    )
    disco = normalize_disco(extraction.provider)
    code = normalize_tariff_code(extraction.tariff_category)
    calc_input, _ = build_calculation_input(extraction, disco, code)
    calc_input, warnings, unverifiable = withhold_status_dependent_checks(calc_input)
    calculation = calculate_bill(select_tariff(load_all_tariff_schedules(), calc_input), calc_input)

    assert unverifiable == frozenset()
    assert not any("were not checked" in w for w in warnings)
    assert grounding.ground_bill(sample, extraction, calculation, unverifiable).findings == []


def test_extraction_uses_prompt_v2_and_it_covers_the_new_fields():
    assert extraction_agent.PROMPT_VERSION == "v2"
    prompt = extraction_agent._load_prompt()
    for field in ("consumer_status", "reading_type", "document_incomplete"):
        assert f"`{field}`" in prompt
