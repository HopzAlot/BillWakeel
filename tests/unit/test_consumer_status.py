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


# --- Review fixes on PR #31 -------------------------------------------------

import re

from services.bill_to_tariff import check_status_fits_units
from services.findings_service import compute_findings
from services.tariff_engine import TariffEngineError


@pytest.mark.parametrize("status, units", [("protected", 323), ("protected", 201), ("lifeline", 101)])
def test_status_that_cannot_fit_the_units_asks_the_user_to_check(status, units):
    with pytest.raises(TariffEngineError, match="Please check the consumer status"):
        check_status_fits_units(status, units)


@pytest.mark.parametrize("status, units", [
    ("protected", 200), ("lifeline", 100), ("unprotected", 323), (None, 323),
])
def test_status_that_fits_the_units_is_accepted(status, units):
    check_status_fits_units(status, units)


def test_iesco_002_read_as_protected_gives_a_plain_message_not_a_slab_error():
    data = json.loads((SAMPLES / "iesco_002.json").read_text())
    extraction = BillExtraction.model_validate(data).model_copy(update={"consumer_status": "protected"})

    with pytest.raises(TariffEngineError) as err:
        compute_findings("iesco_002", extraction)

    assert "Please check the consumer status" in str(err.value)
    assert "last slab" not in str(err.value)


@pytest.mark.parametrize("sample, status", [("iesco_003", "unprotected"), ("k-electric_001", "protected")])
def test_samples_record_the_status_their_image_prints(sample, status):
    data = json.loads((SAMPLES / f"{sample}.json").read_text())
    assert BillExtraction.model_validate(data).consumer_status == status


def test_prompt_v2_has_the_privacy_rule():
    prompt = extraction_agent._load_prompt()
    assert "Privacy:" in prompt
    for identifier in ("names", "addresses", "CNIC", "account or reference numbers", "meter\n  numbers"):
        assert identifier in prompt
    assert "`notes`" in prompt.split("Privacy:")[1]


_PERSONAL_DATA = [
    re.compile(r"\b\d{5}-\d{7}-\d\b"),     # CNIC
    re.compile(r"\b03\d{2}-?\d{7}\b"),     # mobile number
    re.compile(r"\b\d{12,}\b"),            # reference / account numbers
]


@pytest.mark.parametrize("path", sorted(SAMPLES.glob("*.json")), ids=lambda p: p.stem)
def test_sample_ground_truth_holds_no_personal_identifiers(path):
    data = json.loads(path.read_text())
    text = json.dumps({k: v for k, v in data.items() if k in ("notes", "charges", "provider")})
    for pattern in _PERSONAL_DATA:
        assert not pattern.search(text), f"{path.name} looks like it holds personal data: {pattern.pattern}"


# --- Second review of PR #31 -------------------------------------------------

import importlib.util

_EVAL_PATH = Path(__file__).resolve().parents[1] / "eval" / "run_extraction_eval.py"


def _eval_module():
    spec = importlib.util.spec_from_file_location("run_extraction_eval", _EVAL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_prompt_v2_has_the_follow_up_rules():
    prompt = extraction_agent._load_prompt()
    assert "Never use MDI" in prompt                      # k-electric_002 sanctioned load
    assert "Several meters" in prompt and "Never use the first row" in prompt  # lesco_002
    assert '"Till <date>"' in prompt                       # after-due tier
    assert "Payable within due date" in prompt             # iesco_001 by-due total
    assert "redaction" in prompt                           # black boxes are not "incomplete"


def test_older_prompt_can_still_be_loaded_for_the_eval():
    assert extraction_agent._load_prompt("v1").startswith("# Extraction prompt v1")
    assert extraction_agent._load_prompt("v2").startswith("# Extraction prompt v2")


ELECTRICITY = sorted(
    p for p in SAMPLES.glob("*.json") if json.loads(p.read_text())["utility"] == "electricity"
)


@pytest.mark.parametrize("path", ELECTRICITY, ids=lambda p: p.stem)
def test_electricity_ground_truth_records_the_new_fields(path):
    data = json.loads(path.read_text())
    for field in ("consumer_status", "reading_type", "document_incomplete"):
        assert field in data
    assert data["document_incomplete"] is (path.stem == "k-electric_002")  # header cropped
    assert data["reading_type"] is None  # no sample marks its reading actual or estimated


def test_eval_scores_the_new_fields_and_treats_missing_incomplete_as_false():
    module = _eval_module()
    for field in ("consumer_status", "reading_type", "document_incomplete"):
        assert field in module.FIELDS_CHECKED
    assert module._field_matches("document_incomplete", False, None, "gas")
    assert not module._field_matches("document_incomplete", False, True, "electricity")
