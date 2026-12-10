"""Dispute letter endpoint (SCRUM-38).

    POST /bills/{bill_id}/letter   body: {"tone": "polite" | "firm" | "blunt"}

Findings are recalculated from the bill's current (possibly corrected) values
on every call, so a letter is never built on findings that went stale after
an edit. Nothing is sent anywhere: the user reviews and sends the letter.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from agents.letter import NoVerifiedFindingsError, write_letter
from api.bills import session_id_from
from crud.bills import get_extraction
from db import get_db
from models.bill import BillExtraction
from models.letter import LetterRequest, LetterResponse
from services.bill_to_tariff import BillValueError, normalize_disco
from services.findings_service import compute_findings
from services.guardrails import check_bill, verify_findings
from services.tariff_engine import TariffEngineError

router = APIRouter(prefix="/bills", tags=["letters"])


@router.post(
    "/{bill_id}/letter",
    response_model=LetterResponse,
    summary="Draft a dispute letter from the bill's verified findings",
)
async def create_letter(
    request: Request,
    bill_id: str,
    body: LetterRequest | None = None,
    db: Session = Depends(get_db),
):
    """Error mapping:
    - Bill not in this session, or not extracted yet -> 404
    - Values that cannot be recalculated (E4)       -> 422, plain message
    - Bill the guardrails cannot check (E2, unsupported) -> 422
    - Bill cannot be matched to a tariff on file    -> 422
    - Nothing to dispute (no findings, or only under-billed charges) -> 409
    """
    letter_request = body or LetterRequest()
    # Session-scoped (SCRUM-42): a bill in another session is a 404, the same
    # as a bad id.
    extraction_data = get_extraction(db, bill_id, session_id_from(request))
    if extraction_data is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail=f"Bill '{bill_id}' has not been extracted yet."
        )
    extraction = BillExtraction.model_validate(extraction_data)

    # A bill the guardrails say cannot be checked (E2: issued before the tariff
    # coverage on file starts; unsupported provider; missing details) never
    # gets a letter, because every finding on it would be unreliable.
    can_check, reasons, _ = check_bill(extraction)
    if not can_check:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="This bill cannot be checked, so no letter was drafted. " + " ".join(reasons),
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

    # Independent check (SCRUM-44): only findings the guardrails accept can
    # appear in a letter. Rejected ones are dropped with a warning.
    findings = verify_findings(
        findings, normalize_disco(extraction.provider), extraction.billing_month
    )

    try:
        return write_letter(bill_id, extraction, findings, letter_request.tone)
    except NoVerifiedFindingsError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc))
