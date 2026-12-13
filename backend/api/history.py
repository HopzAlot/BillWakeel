"""Bill history endpoints for the caller's session (SCRUM-42, §6.6).

    GET /history            – the session's bills, newest first
    GET /history/{bill_id}  – one bill's saved extraction, findings and warnings

Everything here is scoped by the ``X-Session-Id`` header; a bill that is
not in the caller's session is a 404, exactly like the /bills endpoints
(B8: "another session's bill id").
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from crud.bills import (
    delete_all_for_session,
    delete_bill,
    findings_counts,
    get_bill,
    list_bills_for_session,
)
from crud.findings import get_findings
from db import get_db
from models.bill import BillExtraction
from models.finding import Finding
from models.history import BillSummary, HistoryBill
from services.upload_store import delete_upload_file
from services.usage_guard import clear_session

router = APIRouter(prefix="/history", tags=["history"])


def _session_id(request: Request) -> str:
    """The caller's session id, or "" when the header is missing/malformed.

    An empty id matches no bill, so a missing or malformed header yields an
    empty history and 404s for single-bill lookups (Brief B8) — it can
    never read another session's data. Same rule as the /bills endpoints.
    """
    header = request.headers.get("X-Session-Id", "")
    return header.strip()[:64]


def _summary_from(bill, findings_count: int) -> BillSummary:
    """Shape a DB row into a BillSummary, staying null until extracted."""
    extraction = bill.extraction or {}
    return BillSummary(
        bill_id=bill.bill_id,
        filename=bill.filename,
        utility=extraction.get("utility"),
        provider=extraction.get("provider"),
        billing_month=extraction.get("billing_month"),
        units_consumed=extraction.get("units_consumed"),
        total_payable_by_due_date=extraction.get("total_payable_by_due_date"),
        findings_count=findings_count,
    )


@router.get(
    "",
    response_model=list[BillSummary],
    summary="List the session's bills",
)
async def list_history(
    request: Request,
    utility: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """The caller's bills, newest first. ``?utility=`` filters by type.

    Bills are returned with their findings count so the view can say "no
    findings checked yet" instead of implying a clean bill.

    The CRUD layer orders oldest-first (the shape ``list_history`` feeds to
    the anomaly agent); the human view wants the most recent bills on top,
    so reverse here. The counts are order-independent.
    """
    session_id = _session_id(request)
    bills = list(reversed(list_bills_for_session(db, session_id, utility=utility)))
    counts = findings_counts(db, [bill.bill_id for bill in bills])
    return [_summary_from(bill, counts.get(bill.bill_id, 0)) for bill in bills]


@router.get(
    "/{bill_id}",
    response_model=HistoryBill,
    summary="One bill's saved extraction, findings and warnings",
)
async def get_history_bill(
    request: Request,
    bill_id: str,
    db: Session = Depends(get_db),
):
    """A single bill for the History view.

    A bill that was uploaded but never extracted 404s — there is nothing
    to show yet; the user finishes checking it from the Upload page.
    """
    session_id = _session_id(request)
    bill = get_bill(db, bill_id, session_id)
    if bill is None or bill.extraction is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Bill '{bill_id}' not found or not extracted yet.",
        )

    finding_records = get_findings(db, bill_id, session_id)
    warnings = bill.warnings or []

    return HistoryBill(
        bill_id=bill.bill_id,
        extraction=BillExtraction.model_validate(bill.extraction),
        findings=[
            Finding(
                charge_name=record.charge_name,
                billed_amount_pkr=record.billed_amount_pkr,
                expected_amount_pkr=record.expected_amount_pkr,
                difference_pkr=record.difference_pkr,
                clause_id=record.clause_id,
                clause_text=record.clause_text,
                explanation=record.explanation,
                source_url=record.source_url,
                confidence=record.confidence,
            )
            for record in finding_records
        ],
        warnings=warnings,
    )


def _require_session(request: Request) -> str:
    session_id = _session_id(request)
    if not session_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing X-Session-Id header.",
        )
    return session_id


@router.delete(
    "/{bill_id}",
    summary="Delete one bill and everything saved about it",
)
async def delete_history_bill(
    request: Request,
    bill_id: str,
    db: Session = Depends(get_db),
):
    """Delete the bill, its saved extraction, findings and warnings, and any
    stored image (SCRUM-48). A bill in another session is a 404."""
    session_id = _require_session(request)
    bill = get_bill(db, bill_id, session_id)
    if bill is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Bill '{bill_id}' not found.",
        )
    file_path = bill.file_path
    delete_bill(db, bill_id, session_id)
    delete_upload_file(file_path)
    return {"deleted": 1}


@router.delete(
    "",
    summary="Delete all of this session's data",
)
async def delete_my_data(request: Request, db: Session = Depends(get_db)):
    """Delete every bill of the caller's session, with its findings,
    warnings and any stored image (SCRUM-48). Only the caller's session is
    touched. Returns how many bills were deleted."""
    session_id = _require_session(request)
    count, paths = delete_all_for_session(db, session_id)
    for path in paths:
        delete_upload_file(path)
    clear_session(session_id)  # cached readings and the read count too
    return {"deleted": count}
