"""Recalculate a bill and ground the result: the logic behind
``GET /bills/{bill_id}/findings``, shared with the pipeline (SCRUM-41).

Moved out of ``api/bills.py`` with no change in behaviour. Raises
``TariffEngineError`` when the bill cannot be matched to a tariff on file;
the caller decides how to report that (HTTP 422, or a skipped pipeline step).
"""

from __future__ import annotations

from pathlib import Path

from agents.grounding import ground_bill
from models.bill import BillExtraction
from models.finding import FindingsResponse
from services.bill_to_tariff import (
    build_calculation_input,
    normalize_disco,
    resolve_tariff_code,
    withhold_status_dependent_checks,
)
from services.tariff_engine import (
    calculate_bill,
    load_tariff_schedules,
    select_tariff,
)

_TARIFFS_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "tariffs" / "structured"


def load_all_tariff_schedules() -> list:
    """Load every tariff schedule, from every DISCO's folder.

    A schedule's own `discos` list, not the folder it lives in, decides
    which DISCOs it applies to (select_tariff filters on that). Pakistan's
    electricity tariff is nationally uniform by federal subsidy, so most
    of today's schedules are K-Electric-sourced but declare IESCO and
    LESCO too — scoping this to one DISCO's own folder would wrongly 404
    every IESCO/LESCO bill even though a matching schedule already exists.
    """
    schedules = []
    for subdir in sorted(_TARIFFS_DIR.iterdir()):
        if subdir.is_dir():
            schedules.extend(load_tariff_schedules(subdir))
    return schedules


def compute_findings(bill_id: str, extraction: BillExtraction) -> FindingsResponse:
    """Recalculate from official tariff data (SCRUM-29), then run the
    Tariff-Grounding Agent (SCRUM-31) over the result.

    Raises ``TariffEngineError`` for an unsupported DISCO, no tariff for this
    code/category, or a missing required field.
    """
    disco = normalize_disco(extraction.provider)
    tariff_code, code_warnings = resolve_tariff_code(extraction, disco)
    calc_input, pre_warnings = build_calculation_input(extraction, disco, tariff_code)
    pre_warnings = code_warnings + pre_warnings
    schedules = load_all_tariff_schedules()
    calc_input, status_warnings, unverifiable = withhold_status_dependent_checks(calc_input)
    tariff = select_tariff(schedules, calc_input)
    calculation = calculate_bill(tariff, calc_input)
    calculation.warnings = pre_warnings + status_warnings + calculation.warnings
    return ground_bill(bill_id, extraction, calculation, unverifiable)
