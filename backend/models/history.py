"""Bill history shapes (SCRUM-42, brief section 6.6). Owner: Baig.

``GET /history`` returns a list of ``BillSummary``. A bill is listed even
before it has an extraction — the extraction-derived fields stay null then
— so an uploaded-but-unchecked bill is never silently missing from
history. ``GET /history/{bill_id}`` returns the saved findings for that
bill; a bill that was never extracted has none and 404s.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel

from models.bill import BillExtraction
from models.finding import Finding


class BillSummary(BaseModel):
    bill_id: str
    filename: str
    utility: Optional[str] = None
    provider: Optional[str] = None
    billing_month: Optional[str] = None
    units_consumed: Optional[float] = None
    total_payable_by_due_date: Optional[float] = None
    findings_count: int = 0


class HistoryBill(BaseModel):
    """The saved record behind ``GET /history/{bill_id}``.

    The live recalculation total (``recalculated_total_pkr``) is a property
    of a findings run, not of the saved row, so history shows the findings
    and the warnings of that run.
    """

    bill_id: str
    extraction: BillExtraction
    findings: list[Finding]
    warnings: list[str]
