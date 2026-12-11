"""E7: K-Electric's printed code "A1-R" is read as A-1(a) only for K-Electric
and a sanctioned load under 5 kW (the official schedule's A-1(a) range), and
the user is always told how it was read."""

import json
from pathlib import Path

import pytest

from models.bill import BillExtraction
from services.bill_to_tariff import resolve_tariff_code
from services.tariff_engine import TariffEngineError

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples"


def _bill(code="A1-R", load=2.0):
    return BillExtraction(utility="electricity", provider="K-Electric",
                          tariff_category=code, sanctioned_load_kw=load)


@pytest.mark.parametrize("code", ["A1-R", "a1-r", "A-1-R", "A1R", " A1 - R "])
def test_a1r_under_5_kw_is_read_as_a1a_with_a_warning(code):
    resolved, warnings = resolve_tariff_code(_bill(code), "K-Electric")

    assert resolved == "A-1(a)"
    assert len(warnings) == 1 and "read it as A-1(a)" in warnings[0]


@pytest.mark.parametrize("load", [5.0, 6.0, None, 0.0])
def test_a1r_at_5_kw_or_unknown_load_is_not_guessed(load):
    with pytest.raises(TariffEngineError, match="under 5 kW"):
        resolve_tariff_code(_bill(load=load), "K-Electric")


def test_a1r_is_only_mapped_for_k_electric():
    resolved, warnings = resolve_tariff_code(_bill(), "IESCO")
    assert resolved == "A-1" and warnings == []  # unchanged: no tariff found later


@pytest.mark.parametrize("code, expected", [("A-1a(01)", "A-1(a)"), ("A1a(01)", "A-1(a)")])
def test_other_codes_are_unchanged(code, expected):
    assert resolve_tariff_code(_bill(code), "K-Electric") == (expected, [])


def test_real_sample_k_electric_001_is_read_as_a1a():
    data = json.loads((SAMPLES / "k-electric_001.json").read_text())
    extraction = BillExtraction.model_validate(data)

    resolved, warnings = resolve_tariff_code(extraction, "K-Electric")

    assert extraction.tariff_category == "A1-R" and resolved == "A-1(a)"
    assert "2 kW" in warnings[0]
