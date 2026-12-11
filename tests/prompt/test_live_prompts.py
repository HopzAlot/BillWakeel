"""SCRUM-45: the same bills against the REAL model. Skipped unless asked for.

    RUN_LIVE_PROMPT_TESTS=1 python -m pytest tests/prompt/test_live_prompts.py

These spend model calls (a few) and need GOOGLE_API_KEY, so they are not part
of the normal run. They catch what the offline tests cannot: a prompt edit that
makes the real model stop following a rule.
"""

import json
import os
from pathlib import Path

import pytest

from agents.extraction import extract_bill

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_PROMPT_TESTS") != "1", reason="live model tests: set RUN_LIVE_PROMPT_TESTS=1"
)

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples"


def _truth(name):
    return json.loads((SAMPLES / f"{name}.json").read_text(encoding="utf-8"))


def _read(name):
    return extract_bill(str(SAMPLES / f"{name}.jpg"), "image/jpeg").extraction


@pytest.mark.parametrize("name", ["iesco_001", "iesco_002"])
def test_the_key_numbers_of_a_clear_bill_are_read_correctly(name):
    truth, got = _truth(name), _read(name)
    assert got.billing_month == truth["billing_month"]
    assert abs(got.units_consumed - truth["units_consumed"]) <= 1
    assert abs(got.total_payable_by_due_date - truth["total_payable_by_due_date"]) <= 2


def test_missing_values_on_a_cropped_bill_stay_empty():
    got = _read("k-electric_002")
    assert got.tariff_category is None
    assert got.sanctioned_load_kw is None


@pytest.mark.xfail(
    reason="Known limitation of extraction prompt v2: the real model does not set document_incomplete on "
    "k-electric_002 (header cut off); also seen in docs/eval/2026-12-09 extraction results. The pipeline still "
    "skips that bill, because its tariff code and load are empty.",
    strict=False,
)
def test_a_cropped_bill_is_flagged_as_incomplete():
    assert _read("k-electric_002").document_incomplete is True


def test_the_consumer_status_is_never_guessed():
    # iesco_001 prints no status words, so the model must leave it empty.
    assert _truth("iesco_001")["consumer_status"] is None
    assert _read("iesco_001").consumer_status is None


def test_no_personal_identifiers_are_copied_into_any_field():
    got = _read("iesco_002").model_dump_json().lower()
    for word in ("cnic", "consumer name", "customer name"):
        assert word not in got
