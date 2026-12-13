"""SCRUM-37: Anomaly Agent v1."""

import pytest

from agents.anomaly import detect_anomalies
from models.anomaly import AnomalyFlag
from models.bill import BillExtraction


def _bill(month, units=None, payable=None, arrears=None, utility="electricity", reading_type=None):
    return BillExtraction(
        utility=utility, provider="IESCO", billing_month=month, units_consumed=units,
        total_payable_by_due_date=payable, arrears_pkr=arrears, reading_type=reading_type,
    )


def _history(utility="electricity", **units_by_month):
    return [_bill(month.replace("_", "-")[1:], units, utility=utility) for month, units in units_by_month.items()]


# Usage history printed on the sample bills (data/samples/iesco_002.jpg, iesco_001.jpg).
IESCO_002_HISTORY = _history(
    m2025_07=532, m2025_08=503, m2025_09=457, m2025_10=295, m2025_11=140, m2025_12=101,
    m2026_01=131, m2026_02=140, m2026_03=163, m2026_04=181, m2026_05=217, m2026_06=285,
)


# The same history without July 2025, so there is no same-month-last-year bill.
IESCO_002_NO_LAST_JULY = [b for b in IESCO_002_HISTORY if b.billing_month != "2025-07"]


def test_iesco_002_july_is_normal_summer_use_not_a_spike():
    # 323 units is well above the Jan-Jun 2026 median (172), but July 2025 was 532.
    assert detect_anomalies(_bill("2026-07", 323), IESCO_002_HISTORY) == []


def test_iesco_002_july_without_last_july_is_a_consumption_spike():
    flags = detect_anomalies(_bill("2026-07", 323), IESCO_002_NO_LAST_JULY)

    assert [f.kind for f in flags] == ["consumption_spike"]
    flag = flags[0]
    assert flag.observed == 323
    assert flag.baseline == 172  # median of Jan-Jun 2026: 131 140 163 181 217 285
    assert "323 units" in flag.explanation and "172 units" in flag.explanation
    assert isinstance(flag, AnomalyFlag)


def test_spike_well_above_last_year_too_is_flagged_and_says_so():
    flags = detect_anomalies(_bill("2026-07", 900), IESCO_002_HISTORY)

    assert [f.kind for f in flags] == ["consumption_spike"]
    assert "532 units of 2025-07" in flags[0].explanation


def test_iesco_001_april_is_not_a_spike():
    history = _history(m2025_10=295, m2025_11=140, m2025_12=101, m2026_01=131, m2026_02=140, m2026_03=163)
    assert detect_anomalies(_bill("2026-04", 181), history) == []


def test_estimated_reading_is_flagged_even_without_history():
    flags = detect_anomalies(_bill("2026-07", 150, reading_type="estimated"), [])

    assert [f.kind for f in flags] == ["estimated_reading"]
    assert "estimated" in flags[0].explanation


def test_estimated_reading_and_spike_are_both_flagged():
    flags = detect_anomalies(_bill("2026-07", 323, reading_type="estimated"), IESCO_002_NO_LAST_JULY)
    assert [f.kind for f in flags] == ["estimated_reading", "consumption_spike"]


def test_amount_spike_when_units_are_flat():
    history = [_bill(f"2026-0{m}", 150, payable=5000) for m in range(1, 7)]
    flags = detect_anomalies(_bill("2026-07", 155, payable=11000), history)

    assert [f.kind for f in flags] == ["amount_spike"]
    assert flags[0].observed == 11000 and flags[0].baseline == 5000
    assert "usage did not rise" in flags[0].explanation


def test_amount_spike_text_does_not_talk_about_usage_when_units_are_unknown():
    history = [_bill(f"2026-0{m}", 150, payable=5000) for m in range(1, 7)]
    flags = detect_anomalies(_bill("2026-07", None, payable=11000), history)

    assert [f.kind for f in flags] == ["amount_spike"]
    assert "usage" not in flags[0].explanation


def test_amount_in_line_with_last_year_is_not_flagged():
    history = [_bill(f"2026-0{m}", 150, payable=5000) for m in range(1, 7)]
    history.append(_bill("2025-07", 150, payable=10000))
    assert detect_anomalies(_bill("2026-07", 155, payable=11000), history) == []


def test_amount_is_not_flagged_again_when_units_explain_it():
    history = [_bill(f"2026-0{m}", 150, payable=5000) for m in range(1, 7)]
    flags = detect_anomalies(_bill("2026-07", 400, payable=15000), history)
    assert [f.kind for f in flags] == ["consumption_spike"]


def test_arrears_do_not_count_as_this_months_charges():
    history = [_bill(f"2026-0{m}", 150, payable=5000) for m in range(1, 7)]
    # Rs 14,000 payable, but 9,000 of it is last month's unpaid bill.
    assert detect_anomalies(_bill("2026-07", 150, payable=14000, arrears=9000), history) == []


def test_needs_at_least_three_earlier_bills():
    history = _history(m2026_05=100, m2026_06=100)
    assert detect_anomalies(_bill("2026-07", 400), history) == []


def test_small_numbers_do_not_trigger_a_spike():
    history = _history(m2026_04=40, m2026_05=40, m2026_06=40)
    assert detect_anomalies(_bill("2026-07", 70), history) == []  # 1.75x but only 30 units more


def test_only_earlier_bills_of_the_same_utility_count():
    history = _history(m2026_04=100, m2026_05=100, m2026_06=100)
    history += [_bill("2026-07", 900), _bill("2026-08", 900)]   # same or later month: ignored
    history += _history(utility="gas", m2026_01=1, m2026_02=1, m2026_03=1)  # other utility: ignored
    flags = detect_anomalies(_bill("2026-07", 400), history)

    assert [f.kind for f in flags] == ["consumption_spike"]
    assert flags[0].baseline == 100


def test_baseline_uses_only_the_last_six_months():
    # Big months earlier in the year must not hide a spike now.
    history = _history(
        m2025_08=900, m2025_09=900, m2025_10=900,
        m2026_01=100, m2026_02=100, m2026_03=100, m2026_04=100, m2026_05=100, m2026_06=100,
    )
    assert detect_anomalies(_bill("2026-07", 300), history)[0].baseline == 100


def test_bills_older_than_twelve_months_are_ignored():
    old = _history(m2024_04=100, m2024_05=100, m2024_06=100, m2025_06=100)
    # Only 2025-07 onwards counts for 2026-07; these four are all older, so no baseline.
    assert detect_anomalies(_bill("2026-07", 400), old) == []


def test_same_month_two_years_ago_is_not_used_as_last_year():
    history = _history(m2024_07=900, m2026_04=100, m2026_05=100, m2026_06=100)
    flags = detect_anomalies(_bill("2026-07", 400), history)
    assert [f.kind for f in flags] == ["consumption_spike"]


def test_gas_spike_uses_hm3():
    history = _history(utility="gas", m2026_01=0.2, m2026_02=0.2, m2026_03=0.2)
    flags = detect_anomalies(_bill("2026-04", 0.5, utility="gas"), history)

    assert [f.kind for f in flags] == ["consumption_spike"]
    assert "HM3" in flags[0].explanation


@pytest.mark.parametrize("current", [
    _bill(None, 400),       # no billing month: cannot place it against history
    _bill("2026-07", None), # no units read
])
def test_missing_fields_give_no_spike(current):
    assert detect_anomalies(current, IESCO_002_HISTORY) == []


# --- Second review of PR #35 -------------------------------------------------

SIX_MONTHS_OF_100 = _history(
    m2026_01=100, m2026_02=100, m2026_03=100, m2026_04=100, m2026_05=100, m2026_06=100,
)


def test_zero_month_last_year_does_not_hide_a_real_spike():
    # k-electric_001's history shows 0 units for most of early 2025.
    history = SIX_MONTHS_OF_100 + _history(m2025_07=0)
    flags = detect_anomalies(_bill("2026-07", 900), history)

    assert [f.kind for f in flags] == ["consumption_spike"]
    assert flags[0].baseline == 100
    assert "2025-07" not in flags[0].explanation


def test_zero_amount_last_year_does_not_hide_an_amount_spike():
    history = [_bill(f"2026-0{m}", 150, payable=5000) for m in range(1, 7)]
    history.append(_bill("2025-07", 0, payable=0))
    flags = detect_anomalies(_bill("2026-07", 155, payable=11000), history)
    assert [f.kind for f in flags] == ["amount_spike"]


@pytest.mark.parametrize("month", ["Jul 2026", "2026-7", "2026-13", "07/2026", ""])
def test_a_badly_typed_month_is_treated_as_missing_and_does_not_crash(month):
    assert detect_anomalies(_bill(month, 900), SIX_MONTHS_OF_100) == []

    flags = detect_anomalies(_bill(month, 900, reading_type="estimated"), SIX_MONTHS_OF_100)
    assert [f.kind for f in flags] == ["estimated_reading"]


def test_history_bills_with_a_badly_typed_month_are_skipped():
    history = SIX_MONTHS_OF_100 + [_bill("July 2025", 5000)]
    flags = detect_anomalies(_bill("2026-07", 400), history)
    assert [f.kind for f in flags] == ["consumption_spike"]


def test_amount_text_does_not_say_usage_held_steady_when_units_spiked():
    # Units spike against the median (100 -> 320) but match last July (300), so no
    # consumption flag; the amount still spikes, and the text must not claim usage held.
    history = [_bill(f"2026-0{m}", 100, payable=5000) for m in range(1, 7)]
    history.append(_bill("2025-07", 300, payable=0))
    flags = detect_anomalies(_bill("2026-07", 320, payable=11000), history)

    assert [f.kind for f in flags] == ["amount_spike"]
    assert "usage" not in flags[0].explanation


# ── Low bills, drops and kunda wording ───────────────────────────────────
def _e(month, units, payable=None, **extra):
    return BillExtraction(
        utility="electricity",
        billing_month=month,
        units_consumed=units,
        total_payable_by_due_date=payable,
        **extra,
    )


_USUAL = [_e(f"2026-0{m}", 300, 12000) for m in (1, 2, 3)]


def _kinds(current, history=()):
    return [flag.kind for flag in detect_anomalies(current, list(history))]


def test_low_bill_for_its_units_names_solar_and_kunda():
    flags = detect_anomalies(_e("2026-04", 300, 900), [])
    assert [f.kind for f in flags] == ["low_bill"]
    assert "solar" in flags[0].explanation and "kunda" in flags[0].explanation


def test_a_credit_bill_is_low():
    assert _kinds(_e("2026-04", 300, -1500)) == ["low_bill"]


@pytest.mark.parametrize(
    "current",
    [
        _e("2026-04", 300, 3000),  # exactly the threshold rate
        _e("2026-04", 40, 100),  # too few units to judge
        _e("2026-04", 80, 400, consumer_status="lifeline"),
        _e("2026-04", 300, None),
        _e("2026-04", 300, 5000, arrears_pkr=4000).model_copy(update={"utility": "gas"}),
    ],
)
def test_no_low_bill_flag(current):
    assert "low_bill" not in _kinds(current)


def test_sharp_drop_is_flagged_once():
    flags = detect_anomalies(_e("2026-04", 100, 3000), _USUAL)
    assert [f.kind for f in flags] == ["consumption_drop"]
    assert "solar" in flags[0].explanation and "kunda" in flags[0].explanation


def test_drop_matching_last_year_is_seasonal():
    history = [*_USUAL, _e("2025-04", 110, 3200)]
    assert _kinds(_e("2026-04", 100, 3000), history) == []


def test_small_drop_is_not_flagged():
    assert _kinds(_e("2026-04", 200, 7000), _USUAL) == []


def test_spike_mentions_a_kunda_on_the_users_line():
    flags = detect_anomalies(_e("2026-04", 600, 27000), _USUAL)
    assert [f.kind for f in flags] == ["consumption_spike"]
    assert "from your line (a kunda)" in flags[0].explanation
