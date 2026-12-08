"""Dispute letter endpoint (SCRUM-38).

    POST /bills/{bill_id}/letter   body: {"tone": "polite" | "firm" | "blunt"}

Findings are recalculated from the bill's current (possibly corrected) values
on every call, so a letter is never built on findings that went stale after
an edit. Nothing is sent anywhere: the user reviews and sends the letter.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from agents.letter import NoVerifiedFindingsError, write_letter
from api.bills import _bill_store, _extraction_store
from models.letter import LetterRequest, LetterResponse
from services.bill_to_tariff import BillValueError
from services.findings_service import compute_findings
from services.tariff_engine import TariffEngineError

router = APIRouter(prefix="/bills", tags=["letters"])


@router.post(
    "/{bill_id}/letter",
    response_model=LetterResponse,
    summary="Draft a dispute letter from the bill's verified findings",
)
async def create_letter(bill_id: str, body: LetterRequest | None = None):
    """Error mapping:
    - Unknown bill_id, or not extracted yet        -> 404
    - Values that cannot be recalculated (E4)       -> 422, plain message
    - Bill cannot be matched to a tariff on file    -> 422
    - Nothing to dispute (no findings, or only under-billed charges) -> 409
    """
    request = body or LetterRequest()
    if bill_id not in _bill_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"Bill '{bill_id}' not found.")
    extraction = _extraction_store.get(bill_id)
    if extraction is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail=f"Bill '{bill_id}' has not been extracted yet."
        )

    try:
        findings = compute_findings(bill_id, extraction)
    except BillValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except TariffEngineError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Could not match this bill to a tariff on file: {exc}",
        )
    # TODO(SCRUM-44): pass `findings` through guardrails.verify_findings once it is
    # in dev. Until then only grounding's own citation gate applies, and SCRUM-38
    # is not Done.

    try:
        return write_letter(bill_id, extraction, findings, request.tone)
    except NoVerifiedFindingsError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc))
