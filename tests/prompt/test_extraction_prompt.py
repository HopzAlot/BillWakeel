"""SCRUM-45: the extraction agent with the model replaced by fixtures.

The fixtures are real hand-labelled bills from data/samples (a clean IESCO
bill, a K-Electric bill with its header cropped, and an SNGPL gas bill). The
model is replaced so these run offline in CI; tests/prompt/test_live_prompts.py
runs the same bills against the real model when asked to.
"""

import base64
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from agents import extraction as extraction_agent
from agents import orchestrator
from agents.extraction import ExtractionError, extract_bill
from models.bill import BillExtraction

FIXTURES = Path(__file__).parent / "fixtures" / "extraction"
NAMES = ["clean_electricity", "cropped_header", "gas"]
JPG = b"\xff\xd8\xff\xe0" + b"0" * 64


def fixture(name) -> BillExtraction:
    return BillExtraction.model_validate(json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8")))


class FakeLlm:
    def with_structured_output(self, schema):
        assert schema is BillExtraction  # the model is asked for exactly our schema
        return self


@pytest.fixture
def sent(monkeypatch):
    """Capture what would be sent to the model; the reply is set per test."""
    box = {"messages": [], "replies": []}

    monkeypatch.setattr(extraction_agent, "get_llm", lambda temperature=0.0: FakeLlm())

    def fake_invoke(llm, messages):
        box["messages"].append(messages)
        reply = box["replies"].pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(extraction_agent, "invoke_with_retry", fake_invoke)
    return box


@pytest.fixture
def image(tmp_path):
    path = tmp_path / "bill.jpg"
    path.write_bytes(JPG)
    return str(path)


@pytest.mark.parametrize("name", NAMES)
def test_the_models_reading_is_returned_unchanged_with_its_prompt_version(sent, image, name):
    sent["replies"] = [fixture(name)]
    result = extract_bill(image, "image/jpeg")
    assert result.extraction == fixture(name)
    assert result.prompt_version == extraction_agent.PROMPT_VERSION


def test_the_message_is_the_prompt_text_plus_the_image_and_nothing_personal(sent, image):
    sent["replies"] = [fixture("clean_electricity")]
    extract_bill(image, "image/jpeg")

    parts = sent["messages"][0][0]["content"]
    text = next(p for p in parts if p["type"] == "text")["text"]
    media = next(p for p in parts if p["type"] == "media")
    assert text == (Path(extraction_agent._PROMPT_PATH).read_text())
    assert media["mime_type"] == "image/jpeg"
    assert base64.b64decode(media["data"]) == JPG
    assert "bill.jpg" not in text  # the file name is never sent to the model


def test_values_the_bill_does_not_show_stay_null_not_guessed(sent, image):
    # k-electric_002 has its header cut off: its label has no tariff code and no load.
    cropped = fixture("cropped_header")
    sent["replies"] = [cropped]
    got = extract_bill(image, "image/jpeg").extraction
    assert got.document_incomplete is True
    assert got.tariff_category is None
    assert got.sanctioned_load_kw is None


def test_a_reply_that_fails_validation_is_tried_once_more(sent, image):
    try:
        BillExtraction.model_validate({"utility": "not-a-utility"})
    except ValidationError as error:
        bad = error
    sent["replies"] = [bad, fixture("clean_electricity")]
    result = extract_bill(image, "image/jpeg")
    assert len(sent["messages"]) == 2
    assert result.extraction == fixture("clean_electricity")


def test_two_unreadable_replies_give_a_clear_error(sent, image):
    try:
        BillExtraction.model_validate({"utility": "not-a-utility"})
    except ValidationError as error:
        bad = error
    sent["replies"] = [bad, bad]
    with pytest.raises(ExtractionError, match="Could not parse"):
        extract_bill(image, "image/jpeg")


def test_a_reply_of_the_wrong_type_is_an_error_not_a_guess(sent, image):
    sent["replies"] = [{"utility": "electricity"}, "just text"]
    with pytest.raises(ExtractionError):
        extract_bill(image, "image/jpeg")


# ── what the rest of the app does with each kind of reading ─────────────
@pytest.mark.parametrize(
    "name, status, mentions",
    [
        ("clean_electricity", "ok", None),
        ("cropped_header", "skipped", "cropped"),
        ("gas", "skipped", "Only electricity"),
    ],
)
def test_each_fixture_is_handled_sensibly_by_the_pipeline(name, status, mentions):
    findings, step = orchestrator._grounding_step("b", fixture(name))
    assert step.status == status
    if mentions:
        assert mentions in step.detail
