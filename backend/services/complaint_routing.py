"""Complaint-destination lookup (SCRUM-40).

Reads ``data/routing/complaint_destinations.json``. A row counts as *verified*
only when it records an official source URL and a verification date; a row
without either is treated as "nothing verified yet" and the endpoint reports
404 rather than serving an empty placeholder.
"""

from __future__ import annotations

import json
from pathlib import Path

from models.routing import ComplaintDestination
from services.bill_to_tariff import normalize_provider

_ROUTING_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "routing"
_DATA_FILE = _ROUTING_DIR / "complaint_destinations.json"


def _load_rows() -> list[ComplaintDestination]:
    """The verified destination rows, or [] when the file is absent.

    A row must record ``source_url`` and ``verified_on`` before it is
    validated: those are the "this was checked on an official page" fields
    (Brief B3.2). Without them, ``ComplaintDestination`` would reject the
    row and the whole lookup would fail, so they are screened first."""
    if not _DATA_FILE.exists():
        return []
    raw = json.loads(_DATA_FILE.read_text(encoding="utf-8"))
    verified = [
        r
        for r in raw
        if str(r.get("source_url", "")).strip() and r.get("verified_on")
    ]
    return [ComplaintDestination.model_validate(r) for r in verified]


def get_destination(provider: str) -> ComplaintDestination | None:
    """The verified destination for a provider name (full company name OK),
    or None. Unknown providers and unverified rows both return None; the
    endpoint turns that into a 404."""
    canonical = normalize_provider(provider)
    if canonical is None:
        return None
    for row in _load_rows():
        if row.provider == canonical:
            return row
    return None


def available_providers() -> list[str]:
    """Canonical provider names with at least one verified destination."""
    return sorted({row.provider for row in _load_rows()})
