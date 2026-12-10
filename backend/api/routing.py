"""Complaint-destination endpoint (SCRUM-40, contract 6.5).

    GET /complaint-destinations/{provider}

Bills print the provider's full company name, so the path accepts that and
normalises it (K-Electric / IESCO / LESCO / SNGPL / SSGC). Returns the one
verified destination for the provider, or 404 when nothing is verified yet —
404, not 500, because a missing contact is an expected state (Brief B3.2:
never invent one).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from models.routing import ComplaintDestination
from services.complaint_routing import get_destination

router = APIRouter(prefix="/complaint-destinations", tags=["complaints"])


@router.get("/{provider}", response_model=ComplaintDestination)
def complaint_destination(provider: str) -> ComplaintDestination:
    destination = get_destination(provider)
    if destination is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"No verified complaint destination for '{provider}' yet. "
                "We only show contact details recorded from the company's "
                "official page, and none is recorded for this provider."
            ),
        )
    return destination
