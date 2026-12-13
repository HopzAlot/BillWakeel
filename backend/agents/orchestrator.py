"""Pipeline orchestrator (SCRUM-41, brief section 6.7).

One call runs the four steps in a fixed order for a bill that belongs to the
caller's session:

    extraction -> grounding -> guardrails -> anomaly

* Extraction runs only if the bill has no saved extraction, so the user's
  corrections are never overwritten.
* Each step ends ``ok``, ``skipped`` (it could not or should not run, with a
  plain reason) or ``failed`` (something broke). A step that does not end
  ``ok`` never removes the results of earlier steps, and a later step still
  runs when it does not depend on the failed one: anomaly detection needs only
  the extraction and the history, so it runs even when grounding is skipped.
* Findings are fail-closed: if the guardrails step breaks, no finding is shown.
* The language model never decides whether a charge is wrong. Grounding's code
  does the arithmetic; the guardrails check each citation independently.
* No retries are added here. ``invoke_with_retry`` already retries once on a
  server error, and the per-minute limit is checked in ``services.gemini``.
"""

from __future__ import annotations

import logging
import threading

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from agents.anomaly import detect_anomalies
from agents.extraction import PROMPT_VERSION, ExtractionError, extract_bill
from crud.bills import get_bill, list_history, save_extraction
from crud.findings import save_findings
from models.anomaly import AnomalyFlag
from models.bill import BillExtraction
from models.finding import FindingsResponse
from models.pipeline import PipelineResponse, PipelineStep
from services.bill_to_tariff import BillValueError, check_bill_values, normalize_disco
from services.findings_service import compute_findings
from services.gemini import GeminiError
from services.guardrails import check_bill, verify_findings
from services.tariff_engine import TariffEngineError
from services.upload_store import discard_image
from services.usage_guard import UsageLimitError, read_bill

logger = logging.getLogger(__name__)


class PipelineBillNotFound(Exception):
    """The bill is not in this session (the same as a bad id)."""


class PipelineBusy(Exception):
    """The same bill is already being analysed."""


class PipelineExtractionError(Exception):
    """Extraction was needed and failed, so there is nothing to build on.

    ``rate_limited`` tells the API to answer 429 instead of 502.
    """

    def __init__(self, message: str, *, rate_limited: bool = False, unreadable: bool = False):
        super().__init__(message)
        self.rate_limited = rate_limited
        self.unreadable = unreadable


# Bills being analysed right now in this process. A second call for the same
# bill is refused instead of running every step twice (and calling the model
# twice) against the same row.
_running: set[str] = set()
_running_lock = threading.Lock()


def _claim(bill_id: str) -> None:
    with _running_lock:
        if bill_id in _running:
            raise PipelineBusy(f"Bill '{bill_id}' is already being analysed.")
        _running.add(bill_id)


def _release(bill_id: str) -> None:
    with _running_lock:
        _running.discard(bill_id)


def _is_rate_limit(exc: GeminiError) -> bool:
    return "rate limit" in str(exc).lower()


def _extraction_step(db: Session, bill, session_id: str) -> tuple[BillExtraction, PipelineStep]:
    if bill.extraction is not None:
        return (
            BillExtraction.model_validate(bill.extraction),
            PipelineStep(
                name="extraction",
                status="skipped",
                detail="This bill was already read, so your saved values were used.",
            ),
        )
    try:
        result = read_bill(
            session_id,
            bill.file_path,
            bill.content_type,
            extract_fn=extract_bill,
            prompt_version=PROMPT_VERSION,
        )
    except UsageLimitError as exc:
        raise PipelineExtractionError(str(exc), rate_limited=True) from exc
    except GeminiError as exc:
        raise PipelineExtractionError(
            f"Reading the bill failed: {exc}", rate_limited=_is_rate_limit(exc)
        ) from exc
    except ExtractionError as exc:
        raise PipelineExtractionError(
            f"The bill could not be read from the upload: {exc}", unreadable=True
        ) from exc
    save_extraction(db, bill.bill_id, session_id, result.extraction)
    discard_image(db, bill.bill_id, session_id, bill.file_path)
    return result.extraction, PipelineStep(name="extraction", status="ok")


def _grounding_step(
    bill_id: str, extraction: BillExtraction
) -> tuple[FindingsResponse | None, PipelineStep]:
    """Recalculate and ground. Known reasons not to check are ``skipped``."""
    # A clear message for a value the user can correct (E4) comes first.
    if extraction.units_consumed is not None and extraction.sanctioned_load_kw is not None:
        try:
            check_bill_values(extraction.units_consumed, extraction.sanctioned_load_kw)
        except BillValueError as exc:
            return None, PipelineStep(name="grounding", status="skipped", detail=str(exc))

    if extraction.utility == "unknown":
        # The reader found no bill on the page (a back page, a notice, a photo of
        # something else). "Only electricity bills can be checked" would be wrong
        # here, and the user needs to know what to do next.
        return None, PipelineStep(
            name="grounding",
            status="skipped",
            detail=(
                "This does not look like the side of a bill that shows the charges, so it was "
                "not checked. Please upload the front of the bill: a flat, well-lit photo or the PDF."
            ),
        )

    can_check, reasons, check_warnings = check_bill(extraction)
    if not can_check:
        # A gas bill has no electricity company or sanctioned load, so the
        # other reasons would only be noise: say the one that matters.
        only = [r for r in reasons if r.startswith("Only electricity")]
        reasons = only or reasons
        return None, PipelineStep(
            name="grounding",
            status="skipped",
            detail="This bill was not checked. " + " ".join(reasons),
        )

    try:
        response = compute_findings(bill_id, extraction)
    except BillValueError as exc:
        return None, PipelineStep(name="grounding", status="skipped", detail=str(exc))
    except TariffEngineError as exc:
        return None, PipelineStep(
            name="grounding",
            status="skipped",
            detail=f"Could not match this bill to a tariff on file: {exc}",
        )
    except Exception:  # noqa: BLE001 - a step must report, never crash the run
        logger.exception("grounding step failed for bill %s", bill_id)
        return None, PipelineStep(
            name="grounding",
            status="failed",
            detail="Checking this bill against the tariff failed unexpectedly. Please try again.",
        )

    # Warnings from the bill-level check (E6, charges that do not add up) must
    # reach the user next to the findings.
    merged = list(response.warnings)
    merged.extend(w for w in check_warnings if w not in merged)
    return response.model_copy(update={"warnings": merged}), PipelineStep(
        name="grounding", status="ok"
    )


def _guardrails_step(
    findings: FindingsResponse | None, extraction: BillExtraction
) -> tuple[FindingsResponse | None, PipelineStep]:
    if findings is None:
        return None, PipelineStep(
            name="guardrails",
            status="skipped",
            detail="There were no findings to verify.",
        )
    try:
        verified = verify_findings(
            findings, normalize_disco(extraction.provider), extraction.billing_month
        )
    except Exception:  # noqa: BLE001
        logger.exception("guardrails step failed for bill %s", findings.bill_id)
        # Fail closed: findings that were not verified are not shown.
        withheld = findings.model_copy(
            update={
                "findings": [],
                "warnings": [
                    *findings.warnings,
                    "Findings were withheld because they could not be verified. Please try again.",
                ],
            }
        )
        return withheld, PipelineStep(
            name="guardrails",
            status="failed",
            detail="The independent check of the findings failed, so none are shown.",
        )
    return verified, PipelineStep(name="guardrails", status="ok")


def _anomaly_step(
    db: Session, bill_id: str, session_id: str, extraction: BillExtraction
) -> tuple[list[AnomalyFlag], PipelineStep]:
    try:
        history = list_history(
            db, session_id, utility=extraction.utility, exclude_bill_id=bill_id
        )
        flags = detect_anomalies(extraction, history)
    except Exception:  # noqa: BLE001
        logger.exception("anomaly step failed for bill %s", bill_id)
        return [], PipelineStep(
            name="anomaly",
            status="failed",
            detail="Comparing this bill with your earlier bills failed unexpectedly.",
        )
    return flags, PipelineStep(name="anomaly", status="ok")


def run_pipeline(db: Session, bill_id: str, session_id: str) -> PipelineResponse:
    """Run the four steps for one bill in the caller's session.

    Raises ``PipelineBillNotFound``, ``PipelineBusy`` or
    ``PipelineExtractionError``; every other problem is a step status.
    """
    bill = get_bill(db, bill_id, session_id)
    if bill is None:
        raise PipelineBillNotFound(f"Bill '{bill_id}' not found.")

    _claim(bill_id)
    try:
        extraction, extraction_step = _extraction_step(db, bill, session_id)
        findings, grounding_step = _grounding_step(bill_id, extraction)
        findings, guardrails_step = _guardrails_step(findings, extraction)
        anomalies, anomaly_step = _anomaly_step(db, bill_id, session_id, extraction)

        if findings is not None:
            try:
                save_findings(db, bill_id, session_id, findings.findings, findings.warnings)
            except SQLAlchemyError:
                db.rollback()
                logger.exception("could not save findings for bill %s", bill_id)
                findings = findings.model_copy(
                    update={
                        "warnings": [
                            *findings.warnings,
                            "These results could not be saved to your history.",
                        ]
                    }
                )

        return PipelineResponse(
            bill_id=bill_id,
            steps=[extraction_step, grounding_step, guardrails_step, anomaly_step],
            extraction=extraction,
            findings=findings,
            anomalies=anomalies,
        )
    finally:
        _release(bill_id)
