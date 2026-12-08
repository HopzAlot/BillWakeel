"""Anomaly Agent v1 (SCRUM-37): flags a bill that looks unusual next to the
customer's own past bills.

Detection is plain statistics in code, like the tariff maths (decision 1 in
the roadmap): no LLM call decides whether something is unusual. The
explanation is also written from a fixed template, so v1 makes no Gemini
call at all and cannot invent a number.

Three flags, matching `models.anomaly.AnomalyFlag`:
- ``estimated_reading``: the bill marks the meter reading as estimated
  (``reading_type`` from extraction prompt v2, SCRUM-51).
- ``consumption_spike``: units are well above the median of recent bills.
- ``amount_spike``: this month's charges are well above the median of recent
  bills while units are not. If units also spiked, the consumption flag
  already explains the higher bill, so the amount is not flagged twice.

Flags are a prompt to check, never a claim that the bill is wrong.
"""

from __future__ import annotations

from statistics import median
from typing import Optional

from models.anomaly import AnomalyFlag
from models.bill import BillExtraction

# How many earlier bills form the baseline, and how many are needed at all.
BASELINE_MONTHS = 6
MIN_HISTORY = 3

# A month counts as a spike when it is at least this many times the baseline...
SPIKE_RATIO = 1.5
# ...and also at least this much higher, so small numbers do not trigger it
# (40 -> 70 units is 1.75x but not worth a flag).
MIN_UNITS_INCREASE = {"electricity": 50.0, "gas": 0.1}
MIN_AMOUNT_INCREASE_PKR = 1000.0


def detect_anomalies(
    current: BillExtraction, history: list[BillExtraction]
) -> list[AnomalyFlag]:
    """Return the anomaly flags for ``current`` given the customer's earlier
    bills. ``history`` may be empty or unordered and may include the current
    month; only earlier bills of the same utility are used."""
    flags: list[AnomalyFlag] = []

    if current.reading_type == "estimated":
        flags.append(_estimated_reading_flag(current))

    past = _earlier_bills(current, history)

    units_flag = _consumption_spike(current, past)
    if units_flag is not None:
        flags.append(units_flag)
    else:
        amount_flag = _amount_spike(current, past)
        if amount_flag is not None:
            flags.append(amount_flag)

    return flags


def _earlier_bills(
    current: BillExtraction, history: list[BillExtraction]
) -> list[BillExtraction]:
    """Most recent first, at most BASELINE_MONTHS, one per month."""
    if current.billing_month is None:
        return []
    by_month: dict[str, BillExtraction] = {}
    for bill in history:
        if (
            bill.billing_month is not None
            and bill.billing_month < current.billing_month
            and bill.utility == current.utility
        ):
            by_month[bill.billing_month] = bill
    recent = sorted(by_month, reverse=True)[:BASELINE_MONTHS]
    return [by_month[month] for month in recent]


def _current_charges_pkr(bill: BillExtraction) -> Optional[float]:
    """This month's charges: the payable amount without carried-over arrears."""
    if bill.total_payable_by_due_date is None:
        return None
    return bill.total_payable_by_due_date - (bill.arrears_pkr or 0.0)


def _is_spike(observed: float, baseline: float, min_increase: float) -> bool:
    return (
        baseline > 0
        and observed >= SPIKE_RATIO * baseline
        and observed - baseline >= min_increase
    )


def _consumption_spike(
    current: BillExtraction, past: list[BillExtraction]
) -> Optional[AnomalyFlag]:
    values = [b.units_consumed for b in past if b.units_consumed is not None]
    if current.units_consumed is None or len(values) < MIN_HISTORY:
        return None

    baseline = median(values)
    observed = current.units_consumed
    min_increase = MIN_UNITS_INCREASE.get(current.utility, 0.0)
    if not _is_spike(observed, baseline, min_increase):
        return None

    unit = "HM3" if current.utility == "gas" else "units"
    return AnomalyFlag(
        kind="consumption_spike",
        billing_month=current.billing_month,
        observed=observed,
        baseline=baseline,
        explanation=(
            f"This bill shows {observed:g} {unit}, about {observed / baseline:.1f} times "
            f"your usual {baseline:g} {unit} (the middle value of your last "
            f"{len(values)} bills). This can be real extra use, for example in summer, "
            "but it is worth checking that the meter reading on the bill matches your meter."
        ),
    )


def _amount_spike(
    current: BillExtraction, past: list[BillExtraction]
) -> Optional[AnomalyFlag]:
    observed = _current_charges_pkr(current)
    values = [v for v in (_current_charges_pkr(b) for b in past) if v is not None]
    if observed is None or len(values) < MIN_HISTORY:
        return None

    baseline = median(values)
    if not _is_spike(observed, baseline, MIN_AMOUNT_INCREASE_PKR):
        return None

    return AnomalyFlag(
        kind="amount_spike",
        billing_month=current.billing_month,
        observed=round(observed, 2),
        baseline=round(baseline, 2),
        explanation=(
            f"This month's charges are Rs {observed:,.0f}, about {observed / baseline:.1f} "
            f"times your usual Rs {baseline:,.0f} (the middle value of your last "
            f"{len(values)} bills), while your usage did not rise by as much. A tariff, "
            "tax or adjustment change can cause this; the findings show which "
            "charges were checked against the published tariff."
        ),
    )


def _estimated_reading_flag(current: BillExtraction) -> AnomalyFlag:
    return AnomalyFlag(
        kind="estimated_reading",
        billing_month=current.billing_month,
        observed=current.units_consumed,
        explanation=(
            "The bill marks this meter reading as estimated, so the units charged may "
            "not match what your meter shows. You can compare it with your meter and "
            "ask the utility for an actual reading."
        ),
    )
