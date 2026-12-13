"""Anomaly Agent v1 (SCRUM-37): flags a bill that looks unusual next to the
customer's own past bills.

Detection is plain statistics in code, like the tariff maths (decision 1 in
the roadmap): no LLM call decides whether something is unusual. The
explanation is also written from a fixed template, so v1 makes no Gemini
call at all and cannot invent a number.

Five flags, matching `models.anomaly.AnomalyFlag`:
- ``estimated_reading``: the bill marks the meter reading as estimated
  (``reading_type`` from extraction prompt v2, SCRUM-51).
- ``consumption_spike``: units are well above the median of recent bills.
- ``amount_spike``: this month's charges are well above the median of recent
  bills while units are not. If units also spiked, the consumption flag
  already explains the higher bill, so the amount is not flagged twice.
- ``low_bill``: an electricity bill charges very little for the units it
  shows. Needs no history.
- ``consumption_drop``: electricity units are well below the median of recent
  bills. Not raised when ``low_bill`` already is.

The last two name solar panels and an unauthorised connection (a "kunda") as
possible reasons, and a consumption spike names a kunda on the user's own line
as one. A bill cannot show which reason is true, so they are never stated as
fact.

Only bills from the 12 months before this one are used. When the same month
last year is among them and was above zero, a spike must also be well above
that month, so normal seasonal use (e.g. summer air conditioning) is not
flagged. A zero month (an empty house, a disconnected meter) says nothing about
the season and is ignored.

A billing month that is not ``YYYY-MM`` (the user can type anything in the
form) is treated like a missing month: no history is used, but an estimated
reading is still flagged.

Flags are a prompt to check, never a claim that the bill is wrong.
"""

from __future__ import annotations

import re
from statistics import median
from typing import Optional

from models.anomaly import AnomalyFlag
from models.bill import BillExtraction

# How many earlier bills form the baseline, and how many are needed at all.
BASELINE_MONTHS = 6
MIN_HISTORY = 3
# Bills older than this many months before the current one are ignored.
HISTORY_WINDOW_MONTHS = 12

# A month counts as a spike when it is at least this many times the baseline...
SPIKE_RATIO = 1.5
# ...and also at least this much higher, so small numbers do not trigger it
# (40 -> 70 units is 1.75x but not worth a flag).
MIN_UNITS_INCREASE = {"electricity": 50.0, "gas": 0.1}
MIN_AMOUNT_INCREASE_PKR = 1000.0

# A drop is at most this fraction of the baseline, and at least this many units.
DROP_RATIO = 0.5
MIN_UNITS_DROP = 50.0
# Below this many rupees per unit a bill is "low for its units". The real sample
# bills run from about Rs 14 to Rs 70 per unit. Lifeline households pay less by
# design, and very small bills are too noisy to judge.
LOW_RUPEES_PER_UNIT = 10.0
MIN_UNITS_FOR_RATE = 50.0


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
    last_year = _same_month_last_year(current, history)

    low_flag = _low_bill(current)
    if low_flag is not None:
        flags.append(low_flag)
    else:
        drop_flag = _consumption_drop(current, past, last_year)
        if drop_flag is not None:
            flags.append(drop_flag)

    units_flag = _consumption_spike(current, past, last_year)
    if units_flag is not None:
        flags.append(units_flag)
    else:
        amount_flag = _amount_spike(current, past, last_year)
        if amount_flag is not None:
            flags.append(amount_flag)

    return flags


_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _valid_month(month: Optional[str]) -> bool:
    return month is not None and bool(_MONTH_RE.match(month))


def _months_before(month: str, count: int) -> str:
    """"2026-07", 12 -> "2025-07"."""
    year, mon = int(month[:4]), int(month[5:7])
    index = year * 12 + (mon - 1) - count
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def _window(
    current: BillExtraction, history: list[BillExtraction]
) -> dict[str, BillExtraction]:
    """Bills of the same utility from the 12 months before ``current``, one per month."""
    if not _valid_month(current.billing_month):
        return {}
    oldest = _months_before(current.billing_month, HISTORY_WINDOW_MONTHS)
    by_month: dict[str, BillExtraction] = {}
    for bill in history:
        if (
            _valid_month(bill.billing_month)
            and oldest <= bill.billing_month < current.billing_month
            and bill.utility == current.utility
        ):
            by_month[bill.billing_month] = bill
    return by_month


def _earlier_bills(
    current: BillExtraction, history: list[BillExtraction]
) -> list[BillExtraction]:
    """Most recent first, at most BASELINE_MONTHS, from the last 12 months."""
    by_month = _window(current, history)
    recent = sorted(by_month, reverse=True)[:BASELINE_MONTHS]
    return [by_month[month] for month in recent]


def _same_month_last_year(
    current: BillExtraction, history: list[BillExtraction]
) -> Optional[BillExtraction]:
    if not _valid_month(current.billing_month):
        return None
    return _window(current, history).get(
        _months_before(current.billing_month, HISTORY_WINDOW_MONTHS)
    )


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
    current: BillExtraction,
    past: list[BillExtraction],
    last_year: Optional[BillExtraction],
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
    last_year_text = ""
    if last_year is not None and (last_year.units_consumed or 0) > 0:
        if not _is_spike(observed, last_year.units_consumed, min_increase):
            return None  # in line with the same month last year: seasonal
        last_year_text = (
            f" It is also well above the {last_year.units_consumed:g} {unit} "
            f"of {last_year.billing_month}."
        )
    kunda_text = (
        " If your own use has not changed, another possible reason is that someone "
        "else is drawing power from your line (a kunda), so it is worth having your "
        "wiring checked."
        if current.utility == "electricity"
        else ""
    )
    return AnomalyFlag(
        kind="consumption_spike",
        billing_month=current.billing_month,
        observed=observed,
        baseline=baseline,
        explanation=(
            f"This bill shows {observed:g} {unit}, about {observed / baseline:.1f} times "
            f"your usual {baseline:g} {unit} (the middle value of your last "
            f"{len(values)} bills).{last_year_text} This can be real extra use, but it is "
            f"worth checking that the meter reading on the bill matches your meter.{kunda_text}"
        ),
    )


def _low_bill(current: BillExtraction) -> Optional[AnomalyFlag]:
    amount = _current_charges_pkr(current)
    units = current.units_consumed
    if (
        current.utility != "electricity"
        or current.consumer_status == "lifeline"
        or amount is None
        or units is None
        or units < MIN_UNITS_FOR_RATE
        or amount >= units * LOW_RUPEES_PER_UNIT
    ):
        return None
    return AnomalyFlag(
        kind="low_bill",
        billing_month=current.billing_month,
        observed=round(amount, 2),
        baseline=round(units * LOW_RUPEES_PER_UNIT, 2),
        explanation=(
            f"This bill charges Rs {amount:,.0f} for {units:g} units, which is low for "
            "that much electricity. One possible reason is solar panels with net "
            "metering. Another is an unauthorised connection (a kunda). A credit or "
            "adjustment on the bill can also cause this. The bill alone cannot show "
            "which it is."
        ),
    )


def _consumption_drop(
    current: BillExtraction,
    past: list[BillExtraction],
    last_year: Optional[BillExtraction],
) -> Optional[AnomalyFlag]:
    values = [b.units_consumed for b in past if b.units_consumed is not None]
    observed = current.units_consumed
    if current.utility != "electricity" or observed is None or len(values) < MIN_HISTORY:
        return None

    def dropped(reference: float) -> bool:
        return observed <= DROP_RATIO * reference and reference - observed >= MIN_UNITS_DROP

    baseline = median(values)
    if not dropped(baseline):
        return None
    if last_year is not None and (last_year.units_consumed or 0) > 0:
        if not dropped(last_year.units_consumed):
            return None  # in line with the same month last year: seasonal

    return AnomalyFlag(
        kind="consumption_drop",
        billing_month=current.billing_month,
        observed=observed,
        baseline=baseline,
        explanation=(
            f"This bill shows {observed:g} units, well below your usual {baseline:g} units "
            f"(the middle value of your last {len(values)} bills). Possible reasons are "
            "solar panels, or power reaching the house without passing through the meter "
            "(a kunda). An empty house, a change of season or a meter fault can also "
            "cause this."
        ),
    )


def _amount_spike(
    current: BillExtraction,
    past: list[BillExtraction],
    last_year: Optional[BillExtraction],
) -> Optional[AnomalyFlag]:
    observed = _current_charges_pkr(current)
    values = [v for v in (_current_charges_pkr(b) for b in past) if v is not None]
    if observed is None or len(values) < MIN_HISTORY:
        return None

    baseline = median(values)
    if not _is_spike(observed, baseline, MIN_AMOUNT_INCREASE_PKR):
        return None

    last_year_amount = _current_charges_pkr(last_year) if last_year is not None else None
    if last_year_amount is not None and last_year_amount > 0 and not _is_spike(
        observed, last_year_amount, MIN_AMOUNT_INCREASE_PKR
    ):
        return None  # in line with the same month last year: seasonal

    # Only say usage did not rise as much when we know this month's units and
    # they did not spike against the median of recent bills.
    usage_text = (
        ", while your usage did not rise by as much"
        if _units_known_and_not_spiking(current, past)
        else ""
    )
    return AnomalyFlag(
        kind="amount_spike",
        billing_month=current.billing_month,
        observed=round(observed, 2),
        baseline=round(baseline, 2),
        explanation=(
            f"This month's charges are Rs {observed:,.0f}, about {observed / baseline:.1f} "
            f"times your usual Rs {baseline:,.0f} (the middle value of your last "
            f"{len(values)} bills){usage_text}. A tariff, "
            "tax or adjustment change can cause this; the findings show which "
            "charges were checked against the published tariff."
        ),
    )


def _units_known_and_not_spiking(
    current: BillExtraction, past: list[BillExtraction]
) -> bool:
    values = [b.units_consumed for b in past if b.units_consumed is not None]
    if current.units_consumed is None or len(values) < MIN_HISTORY:
        return False
    min_increase = MIN_UNITS_INCREASE.get(current.utility, 0.0)
    return not _is_spike(current.units_consumed, median(values), min_increase)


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
