"""SCRUM-48: images are not kept, and a user can delete their data."""

import os
import time

import pytest
from fastapi.testclient import TestClient

import api.bills as bills_api
import agents.orchestrator as orchestrator
from config import settings
from db import get_db
from main import app
from models.bill import BillExtraction, ExtractionResult
from services import upload_store

JPG = b"\xff\xd8\xff\xe0" + b"0" * 100
A = {"X-Session-Id": "session-a"}
B = {"X-Session-Id": "session-b"}
client = TestClient(app)

READ = BillExtraction(
    utility="electricity", provider="IESCO", billing_month="2026-04",
    tariff_category="A-1a(01)", sanctioned_load_kw=1.0, units_consumed=181,
)


def _stub_extract(monkeypatch):
    stub = lambda **k: ExtractionResult(extraction=READ, prompt_version="test", model="stub")  # noqa: E731
    monkeypatch.setattr(bills_api, "extract_bill", stub)
    monkeypatch.setattr(orchestrator, "extract_bill", stub)


def _upload(headers=A):
    r = client.post("/bills", files={"file": ("my-name.jpg", JPG, "image/jpeg")}, headers=headers)
    assert r.status_code == 201
    return r.json()["bill_id"]


def _row(bill_id):
    db = next(app.dependency_overrides[get_db]())
    from models.db_models import Bill

    return db.query(Bill).filter(Bill.bill_id == bill_id).first()


def _files(folder):
    return sorted(p.name for p in folder.iterdir())


# ── images are not retained ──────────────────────────────────────────────
def test_image_is_deleted_once_the_bill_has_been_read(isolated_upload_dir, monkeypatch):
    _stub_extract(monkeypatch)
    bill_id = _upload()
    assert len(_files(isolated_upload_dir)) == 1

    assert client.post(f"/bills/{bill_id}/extract", headers=A).status_code == 200

    assert _files(isolated_upload_dir) == []
    assert _row(bill_id).file_path == ""
    # The numbers read from the bill are kept for the history view.
    assert client.get(f"/history/{bill_id}", headers=A).json()["extraction"]["units_consumed"] == 181


def test_reading_it_again_says_the_photo_is_gone(monkeypatch):
    _stub_extract(monkeypatch)
    bill_id = _upload()
    client.post(f"/bills/{bill_id}/extract", headers=A)

    r = client.post(f"/bills/{bill_id}/extract", headers=A)
    assert r.status_code == 409
    assert "Upload it again" in r.json()["detail"]


def test_image_is_deleted_when_the_pipeline_reads_the_bill(isolated_upload_dir, monkeypatch):
    _stub_extract(monkeypatch)
    monkeypatch.setattr("agents.grounding.get_llm", lambda *a, **k: (_ for _ in ()).throw(Exception("off")))
    bill_id = _upload()
    assert client.post(f"/bills/{bill_id}/analyse", headers=A).status_code == 200
    assert _files(isolated_upload_dir) == []


def test_image_is_kept_when_reading_fails(isolated_upload_dir, monkeypatch):
    from services.gemini import GeminiError

    def boom(**k):
        raise GeminiError("down")

    monkeypatch.setattr(bills_api, "extract_bill", boom)
    bill_id = _upload()
    assert client.post(f"/bills/{bill_id}/extract", headers=A).status_code == 502
    assert len(_files(isolated_upload_dir)) == 1  # so the user can try again


def test_keep_uploads_setting_keeps_the_image(isolated_upload_dir, monkeypatch):
    _stub_extract(monkeypatch)
    monkeypatch.setattr(settings, "keep_uploads", True)
    bill_id = _upload()
    client.post(f"/bills/{bill_id}/extract", headers=A)
    assert len(_files(isolated_upload_dir)) == 1


def test_only_the_generated_name_is_stored_not_the_original(isolated_upload_dir):
    bill_id = _upload()
    assert "my-name" not in _row(bill_id).filename
    assert "my-name" not in "".join(_files(isolated_upload_dir))


def test_images_never_read_are_purged_after_the_retention_time(isolated_upload_dir):
    old = isolated_upload_dir / "old.jpg"
    fresh = isolated_upload_dir / "fresh.jpg"
    keep = isolated_upload_dir / ".gitkeep"
    for f in (old, fresh, keep):
        f.write_bytes(b"x")
    long_ago = time.time() - 3 * 3600
    os.utime(old, (long_ago, long_ago))
    os.utime(keep, (long_ago, long_ago))

    assert upload_store.purge_stale_uploads() == 1
    assert _files(isolated_upload_dir) == [".gitkeep", "fresh.jpg"]


def test_uploading_purges_stale_images(isolated_upload_dir):
    old = isolated_upload_dir / "old.jpg"
    old.write_bytes(b"x")
    long_ago = time.time() - 3 * 3600
    os.utime(old, (long_ago, long_ago))
    _upload()
    assert "old.jpg" not in _files(isolated_upload_dir)


def test_a_path_outside_the_upload_folder_is_never_deleted(tmp_path):
    outside = tmp_path / "precious.txt"
    outside.write_text("keep me")
    assert upload_store.delete_upload_file(str(outside)) is False
    assert outside.exists()
    assert upload_store.delete_upload_file("") is False


# ── delete my data ───────────────────────────────────────────────────────
def _analysed(headers, monkeypatch):
    _stub_extract(monkeypatch)
    monkeypatch.setattr("agents.grounding.get_llm", lambda *a, **k: (_ for _ in ()).throw(Exception("off")))
    bill_id = _upload(headers)
    assert client.post(f"/bills/{bill_id}/analyse", headers=headers).status_code == 200
    return bill_id


def test_delete_one_bill_removes_everything_saved_about_it(isolated_upload_dir, monkeypatch):
    bill_id = _upload()  # never read, so its image is still stored
    assert len(_files(isolated_upload_dir)) == 1

    r = client.delete(f"/history/{bill_id}", headers=A)
    assert r.status_code == 200 and r.json() == {"deleted": 1}
    assert _row(bill_id) is None
    assert _files(isolated_upload_dir) == []
    assert client.get(f"/history/{bill_id}", headers=A).status_code == 404


def test_deleting_a_bill_removes_its_findings_too(monkeypatch):
    from models.db_models import Finding

    bill_id = _analysed(A, monkeypatch)
    db = next(app.dependency_overrides[get_db]())
    db.add(Finding(bill_id=bill_id, charge_name="GST", billed_amount_pkr=2.0, expected_amount_pkr=1.0,
                   difference_pkr=1.0, clause_id="c", clause_text="t", explanation="e", source_url="https://x.gov.pk"))
    db.commit()
    assert db.query(Finding).filter(Finding.bill_id == bill_id).count() == 1

    client.delete(f"/history/{bill_id}", headers=A)
    db.expire_all()
    assert db.query(Finding).filter(Finding.bill_id == bill_id).count() == 0


def test_another_sessions_bill_cannot_be_deleted():
    bill_id = _upload(A)
    assert client.delete(f"/history/{bill_id}", headers=B).status_code == 404
    assert _row(bill_id) is not None


def test_delete_all_removes_only_this_sessions_data(isolated_upload_dir, monkeypatch):
    mine = [_analysed(A, monkeypatch), _analysed(A, monkeypatch)]
    unread = _upload(A)
    theirs = _analysed(B, monkeypatch)

    r = client.delete("/history", headers=A)
    assert r.status_code == 200 and r.json() == {"deleted": 3}
    assert client.get("/history", headers=A).json() == []
    assert all(_row(b) is None for b in mine + [unread])
    assert _row(theirs) is not None
    assert len(client.get("/history", headers=B).json()) == 1
    assert _files(isolated_upload_dir) == []  # the unread bill's image is gone too


def test_delete_all_on_an_empty_history_deletes_nothing():
    assert client.delete("/history", headers=A).json() == {"deleted": 0}


def test_delete_needs_a_session_header():
    assert client.delete("/history").status_code == 400
    bill_id = _upload(A)
    assert client.delete(f"/history/{bill_id}").status_code == 400
    assert _row(bill_id) is not None
