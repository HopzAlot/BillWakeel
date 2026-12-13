"""Session-scoped bill CRUD (SCRUM-42).

Every lookup is filtered by ``session_id``: a bill that belongs to a
different session (or that predates sessions, backfilled to ``""``) is
invisible to this one, which is what makes a foreign ``bill_id`` a 404
rather than a data leak. ``filename`` is the generated on-disk name
(``<bill_id>.<ext>``), never the user's original upload name, so no
personal identifier is retained (Brief §11).
"""

from sqlalchemy import func
from sqlalchemy.orm import Session

from models.bill import BillExtraction
from models.db_models import Bill, Finding


def create_bill(
    db: Session,
    bill_id: str,
    session_id: str,
    filename: str,
    content_type: str,
    size_bytes: int,
    file_path: str,
) -> Bill:
    """Create and persist a bill record for a session."""
    bill = Bill(
        bill_id=bill_id,
        session_id=session_id,
        filename=filename,
        content_type=content_type,
        size_bytes=size_bytes,
        file_path=file_path,
    )
    db.add(bill)
    db.commit()
    db.refresh(bill)
    return bill


def get_bill(db: Session, bill_id: str, session_id: str) -> Bill | None:
    """Fetch a bill by id only within the caller's session.

    ``session_id`` empty (a missing or malformed header) matches nothing,
    so every bill is a 404 rather than a cross-session read.
    """
    if not session_id:
        return None
    return (
        db.query(Bill)
        .filter(Bill.bill_id == bill_id, Bill.session_id == session_id)
        .first()
    )


def save_extraction(
    db: Session,
    bill_id: str,
    session_id: str,
    extraction: BillExtraction,
) -> Bill | None:
    """Save or replace a bill's Pydantic extraction as JSON."""
    bill = get_bill(db, bill_id, session_id)
    if bill is None:
        return None

    bill.extraction = extraction.model_dump(mode="json")
    # The saved findings and warnings describe the OLD values. Drop them so
    # History never shows new values next to a finding from before the edit.
    db.query(Finding).filter(Finding.bill_id == bill_id).delete(
        synchronize_session="fetch"
    )
    bill.warnings = []
    db.commit()
    db.refresh(bill)
    return bill


def get_extraction(
    db: Session,
    bill_id: str,
    session_id: str,
) -> dict | None:
    """Fetch the stored extraction JSON for a bill, or None."""
    bill = get_bill(db, bill_id, session_id)
    return bill.extraction if bill is not None else None


def delete_bill(db: Session, bill_id: str, session_id: str) -> bool:
    """Delete a session's bill record. Returns False if not found."""
    bill = get_bill(db, bill_id, session_id)
    if bill is None:
        return False

    db.delete(bill)
    db.commit()
    return True


def clear_file_path(db: Session, bill_id: str, session_id: str) -> None:
    """Record that the stored image has been deleted (empty path = none kept)."""
    bill = get_bill(db, bill_id, session_id)
    if bill is not None and bill.file_path:
        bill.file_path = ""
        db.commit()


def delete_all_for_session(db: Session, session_id: str) -> tuple[int, list[str]]:
    """Delete every bill (and its findings) of one session.

    Returns (number of bills deleted, stored image paths) so the caller can
    delete the files too. A blank session id deletes nothing.
    """
    if not session_id:
        return 0, []
    bills = db.query(Bill).filter(Bill.session_id == session_id).all()
    paths = [bill.file_path for bill in bills if bill.file_path]
    for bill in bills:
        db.delete(bill)
    db.commit()
    return len(bills), paths


def list_bills_for_session(
    db: Session,
    session_id: str,
    utility: str | None = None,
    exclude_bill_id: str | None = None,
) -> list[Bill]:
    """A session's bills, oldest first, optionally filtered by utility.

    ``utility`` is read from the extraction JSON (the generic ``JSON``
    column stores one serialized object, not queryable sub-columns), so
    that filter runs in Python after the session rows are loaded. A bill
    not yet extracted has no utility and is dropped by the filter.
    """
    query = db.query(Bill).filter(Bill.session_id == session_id)
    if exclude_bill_id:
        query = query.filter(Bill.bill_id != exclude_bill_id)
    bills = query.order_by(Bill.created_at.asc(), Bill.bill_id.asc()).all()
    if utility:
        wanted = utility.lower()
        bills = [
            bill
            for bill in bills
            if (bill.extraction or {}).get("utility", "").lower() == wanted
        ]
    return bills


def list_history(
    db: Session,
    session_id: str,
    utility: str | None = None,
    exclude_bill_id: str | None = None,
) -> list[BillExtraction]:
    """A session's prior bills as extractions, oldest first.

    This is the contract the Anomaly Agent (SCRUM-37) and pipeline
    (SCRUM-41) consume. Bills that have no extraction yet are skipped:
    history is what a past bill *said*, not that it was uploaded.
    """
    bills = list_bills_for_session(
        db, session_id, utility=utility, exclude_bill_id=exclude_bill_id
    )
    history: list[BillExtraction] = []
    for bill in bills:
        if bill.extraction is None:
            continue
        history.append(BillExtraction.model_validate(bill.extraction))
    return history


def findings_counts(db: Session, bill_ids: list[str]) -> dict[str, int]:
    """Number of findings per bill, in one grouped query."""
    if not bill_ids:
        return {}
    rows = (
        db.query(Finding.bill_id, func.count(Finding.id))
        .filter(Finding.bill_id.in_(bill_ids))
        .group_by(Finding.bill_id)
        .all()
    )
    return {bill_id: count for bill_id, count in rows}
