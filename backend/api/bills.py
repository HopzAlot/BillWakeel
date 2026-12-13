"""Bill endpoints — upload, extract, save corrected extraction, and findings.

Implements the Sprint 1 API contract (Brief §8.2) plus the Sprint 2
findings endpoint (Brief §8.4, SCRUM-31) and Sprint 3 session-scoped
persistence (SCRUM-42):

    POST   /bills                    – upload a bill into the caller's session
    POST   /bills/{bill_id}/extract  – run the Extraction Agent
    PUT    /bills/{bill_id}/extraction – save user-corrected values
    GET    /bills/{bill_id}/findings – recalculate and return cited findings

Every bill belongs to a browser session identified by the ``X-Session-Id``
header. A ``bill_id`` that is not in the caller's session is indistinguishable
from a bad one: it 404s (section 6.6), so no session can read another's data.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Request, status
from sqlalchemy.orm import Session

from config import settings
from agents.extraction import PROMPT_VERSION, extract_bill, ExtractionError, ExtractionResult
from crud.bills import create_bill, get_bill, get_extraction, save_extraction
from crud.findings import save_findings
from db import get_db
from models.bill import BillExtraction, BillUploadResponse, ExtractionResponse
from models.finding import FindingsResponse
from services.bill_to_tariff import BillValueError
from services.findings_service import compute_findings
from services.gemini import GeminiError
from services.tariff_engine import TariffEngineError
from services.upload_store import discard_image, purge_stale_uploads
from services.usage_guard import UsageLimitError, read_bill

router = APIRouter(prefix="/bills", tags=["bills"])

# Allowed MIME types for uploads
_ALLOWED_CONTENT_TYPES: set[str] = {
    "image/jpeg",
    "image/png",
    "application/pdf",
}

# Map MIME type to file extension
_EXTENSION_MAP: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "application/pdf": ".pdf",
}


def session_id_from(request: Request) -> str:
    """The caller's session id, or "" when the header is missing or malformed.

    An empty id matches no bill, so requests without a valid session header
    get 404s everywhere (Brief B8: "missing or malformed session header").
    The value is only ever compared in the database, never put in a path,
    so header injection cannot escape the session scope.
    """
    header = request.headers.get("X-Session-Id", "")
    return header.strip()[:64]


def _max_upload_bytes() -> int:
    return settings.max_upload_mb * 1024 * 1024


def _upload_dir() -> Path:
    """The upload directory (see services.upload_store)."""
    from services.upload_store import upload_dir

    return upload_dir()


# ── POST /bills ──────────────────────────────────────────────────────────
@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=BillUploadResponse,
    summary="Upload a bill image or PDF",
)
async def upload_bill(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """Accept a multipart ``file`` upload.

    Validates:
    - content type is jpeg, png, or pdf  (415 if not)
    - file is not empty                  (400 if empty)
    - file size ≤ MAX_UPLOAD_MB          (413 if too large)

    The file is saved as ``data/uploads/<bill_id>.<ext>`` using a
    generated UUID — the original filename is *never* used as a
    filesystem path (security: path-traversal prevention) and is *never
    stored* (privacy: Brief §11). The bill record is written to the
    caller's session (SCRUM-42), so it survives a restart and is invisible
    to every other session.
    """
    # ── Session check: never store a bill under the empty id, or every
    # header-less client would share it.
    session_id = session_id_from(request)
    if not session_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing X-Session-Id header.",
        )

    # ── Content-type validation ──────────────────────────────────────
    if file.content_type not in _ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=(
                f"Unsupported file type '{file.content_type}'. "
                f"Accepted types: {', '.join(sorted(_ALLOWED_CONTENT_TYPES))}."
            ),
        )

    # ── Read the file (don't trust Content-Length header) ────────────
    contents = await file.read()

    # ── Empty-file check ─────────────────────────────────────────────
    if len(contents) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    # ── Size check ───────────────────────────────────────────────────
    max_bytes = _max_upload_bytes()
    if len(contents) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=(
                f"File size ({len(contents)} bytes) exceeds the "
                f"{settings.max_upload_mb} MB limit."
            ),
        )

    # Images that were uploaded but never read are removed after a while.
    purge_stale_uploads()

    # ── Persist to disk under the generated id ───────────────────────
    bill_id = str(uuid.uuid4())
    ext = _EXTENSION_MAP[file.content_type]
    save_path = _upload_dir() / f"{bill_id}{ext}"
    save_path.write_bytes(contents)

    # ── Persist the record in the caller's session ───────────────────
    create_bill(
        db,
        bill_id=bill_id,
        session_id=session_id,
        filename=f"{bill_id}{ext}",
        content_type=file.content_type,
        size_bytes=len(contents),
        file_path=str(save_path),
    )

    return BillUploadResponse(
        bill_id=bill_id,
        filename=f"{bill_id}{ext}",
        content_type=file.content_type,
        size_bytes=len(contents),
    )


# ── POST /bills/{bill_id}/extract ────────────────────────────────────────
@router.post(
    "/{bill_id}/extract",
    response_model=ExtractionResponse,
    summary="Run the Extraction Agent on an uploaded bill",
)
async def extract(
    request: Request,
    bill_id: str,
    db: Session = Depends(get_db),
):
    """Look up the session's bill, call ``extract_bill``, and store the result.

    Error mapping:
    - Bill not in this session → 404
    - GeminiError             → 502 (model call failed)
    - ExtractionError         → 422 (model output unreadable)
    """
    session_id = session_id_from(request)
    bill = get_bill(db, bill_id, session_id)
    if bill is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Bill '{bill_id}' not found.",
        )

    if not bill.file_path or not Path(bill.file_path).is_file():
        # Privacy (SCRUM-48): the image is deleted once the bill has been read.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This bill's photo is no longer stored (it is deleted once read). "
                "Upload it again to read it again."
            ),
        )

    try:
        result: ExtractionResult = read_bill(
            session_id,
            bill.file_path,
            bill.content_type,
            extract_fn=extract_bill,
            prompt_version=PROMPT_VERSION,
        )
    except UsageLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        )
    except GeminiError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Model call failed: {exc}",
        )
    except ExtractionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Could not parse model output: {exc}",
        )

    # Save the extraction so it can be retrieved / edited / re-checked
    save_extraction(db, bill_id, session_id, result.extraction)
    discard_image(db, bill_id, session_id, bill.file_path)

    return ExtractionResponse(
        bill_id=bill_id,
        extraction=result.extraction,
        prompt_version=result.prompt_version,
        model=result.model,
    )


# ── PUT /bills/{bill_id}/extraction ──────────────────────────────────────
@router.put(
    "/{bill_id}/extraction",
    response_model=BillExtraction,
    summary="Save user-corrected extraction values",
)
async def update_extraction(
    request: Request,
    bill_id: str,
    body: BillExtraction,
    db: Session = Depends(get_db),
):
    """Validate the body against ``BillExtraction`` and store it for the session.

    Returns the stored extraction.  Pydantic handles 422 automatically
    if the body doesn't match the schema; a bill that is not in the
    caller's session is a 404.
    """
    if save_extraction(db, bill_id, session_id_from(request), body) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Bill '{bill_id}' not found.",
        )

    return body


# ── GET /bills/{bill_id}/findings ────────────────────────────────────────
@router.get(
    "/{bill_id}/findings",
    response_model=FindingsResponse,
    summary="Recalculate a bill and return cited discrepancy findings",
)
async def get_findings(
    request: Request,
    bill_id: str,
    db: Session = Depends(get_db),
):
    """Recalculate the bill from official tariff data (SCRUM-29) and run
    the Tariff-Grounding Agent (SCRUM-31) over the result.

    Error mapping:
    - Bill not in this session, or not extracted yet → 404
    - Can't match the bill to a tariff on file (unsupported DISCO, no
      tariff for this code/category, missing required field) → 422

    The findings and the response's warnings are saved with the bill
    (SCRUM-42) so the History view (section 6.6) can show them; a failed
    recalculation saves nothing, so an old run never masquerades as a new
    check.
    """
    session_id = session_id_from(request)
    extraction_data = get_extraction(db, bill_id, session_id)
    if extraction_data is None:
        # Either not in this session, or uploaded but not extracted:
        # both are 404, per the pre-SCRUM-42 behaviour.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Bill '{bill_id}' has not been extracted yet.",
        )
    extraction = BillExtraction.model_validate(extraction_data)

    try:
        response = compute_findings(bill_id, extraction)
    except BillValueError as exc:
        # A value the user can check and correct (E4): say only that.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )
    except TariffEngineError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Could not match this bill to a tariff on file: {exc}",
        )

    # Persist for the History view: the last successful run wins, and
    # its warnings are stored so "not checked" is never hidden (E1).
    save_findings(db, bill_id, session_id, response.findings, response.warnings)

    return response
