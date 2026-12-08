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


def test_iesco_002_july_is_a_consumption_spike():
    flags = detect_anomalies(_bill("2026-07", 323), IESCO_002_HISTORY)

    assert [f.kind for f in flags] == ["consumption_spike"]
    flag = flags[0]
    assert flag.observed == 323
    assert flag.baseline == 172  # median of Jan-Jun 2026: 131 140 163 181 217 285
    assert "323 units" in flag.explanation and "172 units" in flag.explanation
    assert isinstance(flag, AnomalyFlag)


def test_iesco_001_april_is_not_a_spike():
    history = _history(m2025_10=295, m2025_11=140, m2025_12=101, m2026_01=131, m2026_02=140, m2026_03=163)
    assert detect_anomalies(_bill("2026-04", 181), history) == []


def test_estimated_reading_is_flagged_even_without_history():
    flags = detect_anomalies(_bill("2026-07", 150, reading_type="estimated"), [])

    assert [f.kind for f in flags] == ["estimated_reading"]
    assert "estimated" in flags[0].explanation


def test_estimated_reading_and_spike_are_both_flagged():
    flags = detect_anomalies(_bill("2026-07", 323, reading_type="estimated"), IESCO_002_HISTORY)
    assert [f.kind for f in flags] == ["estimated_reading", "consumption_spike"]


def test_amount_spike_when_units_are_flat():
    history = [_bill(f"2026-0{m}", 150, payable=5000) for m in range(1, 7)]
    flags = detect_anomalies(_bill("2026-07", 155, payable=11000), history)

    assert [f.kind for f in flags] == ["amount_spike"]
    assert flags[0].observed == 11000 and flags[0].baseline == 5000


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
    # Big summer months a year ago must not hide a spike now.
    history = _history(
        m2025_07=900, m2025_08=900, m2025_09=900,
        m2026_01=100, m2026_02=100, m2026_03=100, m2026_04=100, m2026_05=100, m2026_06=100,
    )
    assert detect_anomalies(_bill("2026-07", 300), history)[0].baseline == 100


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
