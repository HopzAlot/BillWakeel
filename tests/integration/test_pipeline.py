"""SCRUM-41: the pipeline orchestrator, end to end through the API.

Bill values come from the real sample bills' ground-truth files in
``data/samples/`` (labelled by hand against the images), not from our own
engine. The model is switched off for grounding's wording step, so the run is
offline; the extraction step is replaced by a stub where it has to run.
"""

import json
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

import agents.orchestrator as orchestrator
from agents.extraction import ExtractionError
from main import app
from models.bill import BillExtraction, ExtractionResult
from services.gemini import GeminiError

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples"
FAKE_JPG = b"\xff\xd8\xff\xe0" + b"0" * 100
SESSION = {"X-Session-Id": "pipeline-test"}

client = TestClient(app, headers=SESSION)


def sample(name: str, **changes) -> dict:
    data = json.loads((SAMPLES / f"{name}.json").read_text(encoding="utf-8"))
    data.update(changes)
    return BillExtraction.model_validate(data).model_dump(mode="json")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def _raise(*a, **k):
        raise GeminiError("no network in unit tests")

    monkeypatch.setattr("agents.grounding.get_llm", _raise)


def upload(session=SESSION) -> str:
    r = client.post("/bills", files={"file": ("b.jpg", FAKE_JPG, "image/jpeg")}, headers=session)
    assert r.status_code == 201
    return r.json()["bill_id"]


def saved_bill(extraction: dict, session=SESSION) -> str:
    bill_id = upload(session)
    r = client.put(f"/bills/{bill_id}/extraction", json=extraction, headers=session)
    assert r.status_code == 200
    return bill_id


def analyse(bill_id, session=SESSION):
    return client.post(f"/bills/{bill_id}/analyse", headers=session)


def steps(response) -> dict:
    return {s["name"]: s for s in response.json()["steps"]}


def test_steps_always_come_in_the_agreed_order():
    r = analyse(saved_bill(sample("iesco_001")))
    assert r.status_code == 200
    assert [s["name"] for s in r.json()["steps"]] == [
        "extraction", "grounding", "guardrails", "anomaly",
    ]


def test_checkable_real_bill_runs_every_step_and_keeps_saved_values():
    r = analyse(saved_bill(sample("iesco_001")))
    s = steps(r)
    # The user's saved values are used; extraction is not run again.
    assert s["extraction"]["status"] == "skipped"
    assert "already" in s["extraction"]["detail"]
    assert [s[n]["status"] for n in ("grounding", "guardrails", "anomaly")] == ["ok"] * 3
    assert r.json()["findings"]["bill_id"]
    assert r.json()["extraction"]["units_consumed"] == 181


def test_extraction_runs_only_when_the_bill_has_none(monkeypatch):
    truth = BillExtraction.model_validate(sample("iesco_001"))
    calls = []

    def fake_extract(file_path, content_type):
        calls.append(file_path)
        return ExtractionResult(extraction=truth, prompt_version="test", model="stub")

    monkeypatch.setattr(orchestrator, "extract_bill", fake_extract)
    bill_id = upload()

    first = analyse(bill_id)
    assert steps(first)["extraction"]["status"] == "ok"
    assert len(calls) == 1

    # The second run uses the saved extraction; the stub is not called again.
    second = analyse(bill_id)
    assert steps(second)["extraction"]["status"] == "skipped"
    assert len(calls) == 1


def test_corrections_are_never_overwritten(monkeypatch):
    monkeypatch.setattr(
        orchestrator, "extract_bill",
        lambda **k: pytest.fail("extraction must not run when a saved extraction exists"),
    )
    r = analyse(saved_bill(sample("iesco_001", units_consumed=999)))
    assert r.json()["extraction"]["units_consumed"] == 999


@pytest.mark.parametrize("error, code", [
    (GeminiError("Gemini rate limit of 15 calls a minute reached; try again shortly."), 429),
    (GeminiError("Gemini call failed: boom"), 502),
    (ExtractionError("not json"), 422),
])
def test_extraction_failure_is_a_clear_http_error(monkeypatch, error, code):
    def boom(**k):
        raise error

    monkeypatch.setattr(orchestrator, "extract_bill", boom)
    r = analyse(upload())
    assert r.status_code == code
    assert r.json()["detail"]


def test_unsupported_provider_skips_grounding_but_anomaly_still_runs():
    # A gas bill (SNGPL): not checkable against electricity tariffs.
    r = analyse(saved_bill(sample("sngpl_001", reading_type="estimated")))
    s = steps(r)
    assert s["grounding"]["status"] == "skipped"
    assert s["grounding"]["detail"] == (
        "This bill was not checked. Only electricity bills can currently be checked."
    )
    assert s["guardrails"]["status"] == "skipped"
    assert s["anomaly"]["status"] == "ok"
    assert r.json()["findings"] is None
    assert [a["kind"] for a in r.json()["anomalies"]] == ["estimated_reading"]


def test_bill_older_than_the_tariffs_on_file_is_skipped_with_a_reason():
    # lesco_001 is July 2024 (E2): never compared against today's rates.
    r = analyse(saved_bill(sample("lesco_001")))
    s = steps(r)
    assert s["grounding"]["status"] == "skipped"
    assert "not checked" in s["grounding"]["detail"].lower()
    assert r.json()["findings"] is None


def test_cropped_bill_is_skipped_with_a_reason():
    # k-electric_002: header cut off, flagged document_incomplete.
    r = analyse(saved_bill(sample("k-electric_002")))
    s = steps(r)
    assert s["grounding"]["status"] == "skipped"
    assert s["grounding"]["detail"]


def test_negative_units_give_the_plain_message_not_a_server_error():
    r = analyse(saved_bill(sample("iesco_001", units_consumed=-5)))
    assert r.status_code == 200
    s = steps(r)
    assert s["grounding"]["status"] == "skipped"
    assert "net metering" in s["grounding"]["detail"]


def test_guardrails_failure_fails_closed_and_keeps_the_rest(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("guardrails broke")

    monkeypatch.setattr(orchestrator, "verify_findings", boom)
    r = analyse(saved_bill(sample("iesco_001")))
    s = steps(r)
    assert s["grounding"]["status"] == "ok"
    assert s["guardrails"]["status"] == "failed"
    assert s["anomaly"]["status"] == "ok"
    body = r.json()
    assert body["findings"]["findings"] == []
    assert any("could not be verified" in w for w in body["findings"]["warnings"])


def test_anomaly_failure_does_not_lose_the_findings(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("anomaly broke")

    monkeypatch.setattr(orchestrator, "detect_anomalies", boom)
    r = analyse(saved_bill(sample("iesco_001")))
    s = steps(r)
    assert s["anomaly"]["status"] == "failed"
    assert s["grounding"]["status"] == "ok"
    assert r.json()["findings"] is not None
    assert r.json()["anomalies"] == []


def test_grounding_failure_is_reported_and_later_steps_still_run(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("engine broke")

    monkeypatch.setattr(orchestrator, "compute_findings", boom)
    r = analyse(saved_bill(sample("iesco_001")))
    s = steps(r)
    assert s["grounding"]["status"] == "failed"
    assert s["guardrails"]["status"] == "skipped"
    assert s["anomaly"]["status"] == "ok"


def test_a_failed_database_save_still_returns_the_results(monkeypatch):
    def boom(*a, **k):
        raise SQLAlchemyError("disk full")

    monkeypatch.setattr(orchestrator, "save_findings", boom)
    r = analyse(saved_bill(sample("iesco_001")))
    assert r.status_code == 200
    assert any("could not be saved" in w for w in r.json()["findings"]["warnings"])


def test_results_are_saved_for_the_history_view():
    bill_id = saved_bill(sample("iesco_001"))
    analyse(bill_id)
    detail = client.get(f"/history/{bill_id}")
    assert detail.status_code == 200
    assert detail.json()["findings"] == analyse(bill_id).json()["findings"]["findings"]


def test_another_sessions_bill_is_a_404():
    bill_id = saved_bill(sample("iesco_001"))
    assert analyse(bill_id, {"X-Session-Id": "someone-else"}).status_code == 404
    assert analyse("no-such-bill").status_code == 404


def test_a_second_call_for_the_same_bill_is_refused_while_the_first_runs():
    bill_id = saved_bill(sample("iesco_001"))
    orchestrator._claim(bill_id)  # as if another request were mid-run
    try:
        assert analyse(bill_id).status_code == 409
    finally:
        orchestrator._release(bill_id)
    assert analyse(bill_id).status_code == 200


def test_two_simultaneous_calls_never_both_run(monkeypatch):
    bill_id = saved_bill(sample("iesco_001"))
    inside = threading.Event()
    proceed = threading.Event()
    real = orchestrator._grounding_step

    def slow(*a, **k):
        inside.set()
        proceed.wait(timeout=10)
        return real(*a, **k)

    monkeypatch.setattr(orchestrator, "_grounding_step", slow)
    results = {}

    def first():
        results["first"] = analyse(bill_id).status_code

    t = threading.Thread(target=first)
    t.start()
    assert inside.wait(timeout=10)
    second = analyse(bill_id).status_code
    proceed.set()
    t.join(timeout=20)
    assert (results["first"], second) == (200, 409)


def test_other_sessions_bills_do_not_feed_the_anomaly_history():
    # Four earlier IESCO months of 100 units in ANOTHER session must not make
    # a 400-unit bill look like a spike for this session.
    other = {"X-Session-Id": "another-user"}
    for month in ("2026-01", "2026-02", "2026-03", "2026-04"):
        saved_bill(sample("iesco_001", billing_month=month, units_consumed=100), other)
    r = analyse(saved_bill(sample("iesco_001", billing_month="2026-05", units_consumed=400)))
    assert r.json()["anomalies"] == []


def test_full_company_name_from_the_model_is_still_checked():
    # The model often returns the printed company name, not the short form.
    r = analyse(saved_bill(sample("iesco_001", provider="Islamabad Electric Supply Company")))
    assert steps(r)["grounding"]["status"] == "ok"


def test_unsupported_electricity_company_is_skipped_with_a_reason():
    # HAZECO bills are electricity but not a company the app has tariffs for.
    r = analyse(saved_bill(sample("hazeco_002")))
    s = steps(r)
    assert s["grounding"]["status"] == "skipped"
    assert "unsupported" in s["grounding"]["detail"]
    assert s["anomaly"]["status"] == "ok"


def test_time_of_use_bill_is_skipped_with_the_reason():
    r = analyse(saved_bill(sample("iesco_001", tariff_category="A-1b(03)T", consumer_status="unprotected")))
    s = steps(r)
    assert s["grounding"]["status"] == "skipped"
    assert "time-of-use" in s["grounding"]["detail"]
    assert s["anomaly"]["status"] == "ok"


def test_a_wrong_k_electric_quarterly_adjustment_is_reported():
    # K-Electric's quarterly adjustment is a credit (negative), printed as
    # "Uniform Quarterly Adjustment". The guardrails used to drop any finding on
    # it as "expected amount invalid", so an error on that line was never shown.
    # Seeded bill: clean engine values with the adjustment raised by Rs. 500.
    seeded = {
        "utility": "electricity", "provider": "K-Electric", "billing_month": "2026-07",
        "tariff_category": "A-1a(01)", "sanctioned_load_kw": 2.0, "units_consumed": 145,
        "consumer_status": "protected",
        "charges": [
            {"name": "Cost of electricity", "amount_pkr": 1639.45},
            {"name": "Fixed charges", "amount_pkr": 600.0},
            {"name": "Uniform Quarterly Adjustment", "amount_pkr": 212.07},
            {"name": "GST", "amount_pkr": 354.92},
            {"name": "Electricity Duty", "amount_pkr": 20.27},
        ],
    }
    r = analyse(saved_bill(seeded))
    found = {f["charge_name"] for f in r.json()["findings"]["findings"]}
    assert "Uniform Quarterly Adjustment" in found


def test_a_page_that_is_not_the_front_of_a_bill_says_what_to_upload():
    # The reader returns utility "unknown" and an incomplete document for the back
    # page of a bill (an advertisement and instructions): it must not be told
    # "only electricity bills can be checked".
    r = analyse(saved_bill({"utility": "unknown", "document_incomplete": True, "charges": [],
                            "notes": "The image only shows the reverse side of an electricity bill."}))
    detail = steps(r)["grounding"]["detail"]
    assert steps(r)["grounding"]["status"] == "skipped"
    assert "front of the bill" in detail and "Only electricity" not in detail
    assert r.json()["findings"] is None

