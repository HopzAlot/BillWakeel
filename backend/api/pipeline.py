"""Pipeline endpoint (SCRUM-41): POST /bills/{bill_id}/analyse.

Run it after the user has saved corrections. It is a plain ``def`` so FastAPI
runs it in a worker thread: the steps call the model and would otherwise
block the whole server.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from agents.orchestrator import (
    PipelineBillNotFound,
    PipelineBusy,
    PipelineExtractionError,
    run_pipeline,
)
from api.bills import session_id_from
from db import get_db
from models.pipeline import PipelineResponse

router = APIRouter(prefix="/bills", tags=["pipeline"])


@router.post(
    "/{bill_id}/analyse",
    response_model=PipelineResponse,
    summary="Run extraction (if missing), grounding, guardrails and anomaly checks",
)
def analyse(request: Request, bill_id: str, db: Session = Depends(get_db)):
    """Error mapping:
    - Bill not in this session                          -> 404
    - Same bill already being analysed                  -> 409
    - Bill needed reading and the model hit its limit   -> 429
    - Bill needed reading and the model call failed     -> 502
    - Bill needed reading and the output was unreadable -> 422
    Everything after extraction is reported as a step status, not an error.
    """
    try:
        return run_pipeline(db, bill_id, session_id_from(request))
    except PipelineBillNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc))
    except PipelineBusy as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc))
    except PipelineExtractionError as exc:
        if exc.rate_limited:
            code = status.HTTP_429_TOO_MANY_REQUESTS
        elif exc.unreadable:
            code = status.HTTP_422_UNPROCESSABLE_ENTITY
        else:
            code = status.HTTP_502_BAD_GATEWAY
        raise HTTPException(code, detail=str(exc))
