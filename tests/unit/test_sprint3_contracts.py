"""Sprint 3 shared contracts (SCRUM-41): the new models parse, and old data
without the new BillExtraction fields still loads with safe defaults."""

import pytest
from pydantic import ValidationError

from models.anomaly import AnomalyFlag
from models.bill import BillExtraction
from models.letter import LetterRequest, LetterResponse
from models.pipeline import PipelineResponse, PipelineStep
from models.routing import ComplaintDestination


def test_old_extraction_json_gets_safe_defaults():
    extraction = BillExtraction.model_validate({"utility": "electricity", "provider": "IESCO"})
    assert extraction.consumer_status is None
    assert extraction.reading_type is None
    assert extraction.document_incomplete is False


@pytest.mark.parametrize("field,value", [
    ("consumer_status", "household"),
    ("reading_type", "guessed"),
])
def test_new_extraction_fields_reject_unknown_values(field, value):
    with pytest.raises(ValidationError):
        BillExtraction.model_validate({field: value})


def test_letter_tone_defaults_to_polite_and_rejects_others():
    assert LetterRequest().tone == "polite"
    with pytest.raises(ValidationError):
        LetterRequest(tone="rude")


def test_letter_response_requires_every_field():
    with pytest.raises(ValidationError):
        LetterResponse(bill_id="b", tone="polite", subject="s", body="b")


def test_pipeline_step_names_and_statuses_are_closed():
    PipelineStep(name="grounding", status="skipped", detail="Unsupported provider")
    with pytest.raises(ValidationError):
        PipelineStep(name="letter", status="ok")
    with pytest.raises(ValidationError):
        PipelineStep(name="anomaly", status="done")


def test_pipeline_response_defaults_have_no_findings_or_anomalies():
    response = PipelineResponse(bill_id="b", steps=[], extraction=BillExtraction())
    assert response.findings is None
    assert response.anomalies == []


def test_anomaly_kind_is_closed():
    AnomalyFlag(kind="estimated_reading", explanation="Reading marked estimated")
    with pytest.raises(ValidationError):
        AnomalyFlag(kind="other", explanation="x")


def test_complaint_destination_needs_a_source():
    with pytest.raises(ValidationError):
        ComplaintDestination(provider="IESCO", office_name="Complaints", verified_on="2026-12-06")
