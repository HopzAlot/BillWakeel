"""SCRUM-47: the free-tier guards, the reading cache, /health and secrets."""

import re
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.bills as bills_api
import agents.orchestrator as orchestrator
import main
from config import settings
from main import app
from models.bill import BillExtraction, ExtractionResult
from services import gemini, usage_guard
from services.gemini import GeminiError
from services.usage_guard import UsageLimitError, read_bill

A = {"X-Session-Id": "session-a"}
B = {"X-Session-Id": "session-b"}
JPG = b"\xff\xd8\xff\xe0" + b"0" * 100
client = TestClient(app)

READ = ExtractionResult(
    extraction=BillExtraction(utility="electricity", provider="IESCO", billing_month="2026-04",
                              tariff_category="A-1a(01)", sanctioned_load_kw=1.0, units_consumed=181),
    prompt_version="test", model="stub",
)


class Counter:
    def __init__(self):
        self.calls = 0

    def __call__(self, file_path, content_type):
        self.calls += 1
        return READ.model_copy(deep=True)


def _image(tmp_path, name, data=JPG):
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


# ── cache ────────────────────────────────────────────────────────────────
def test_the_same_image_in_the_same_session_is_read_once(tmp_path):
    fn = Counter()
    one = read_bill("s1", _image(tmp_path, "a.jpg"), "image/jpeg", fn, "v2")
    two = read_bill("s1", _image(tmp_path, "b.jpg"), "image/jpeg", fn, "v2")  # same bytes
    assert fn.calls == 1
    assert one == two and one is not two  # a copy, so edits cannot leak back into the cache


def test_the_cache_is_per_session_and_per_image_and_per_prompt(tmp_path):
    fn = Counter()
    p = _image(tmp_path, "a.jpg")
    read_bill("s1", p, "image/jpeg", fn, "v2")
    read_bill("s2", p, "image/jpeg", fn, "v2")                       # another session
    read_bill("s1", _image(tmp_path, "c.jpg", JPG + b"1"), "image/jpeg", fn, "v2")  # another image
    read_bill("s1", p, "image/jpeg", fn, "v3")                       # another prompt version
    assert fn.calls == 4


def test_a_failed_reading_is_not_cached(tmp_path):
    p = _image(tmp_path, "a.jpg")
    calls = []

    def flaky(file_path, content_type):
        calls.append(1)
        if len(calls) == 1:
            raise GeminiError("down")
        return READ.model_copy(deep=True)

    with pytest.raises(GeminiError):
        read_bill("s1", p, "image/jpeg", flaky, "v2")
    read_bill("s1", p, "image/jpeg", flaky, "v2")
    assert len(calls) == 2


def test_cache_entries_expire(tmp_path, monkeypatch):
    fn = Counter()
    p = _image(tmp_path, "a.jpg")
    now = [1000.0]
    monkeypatch.setattr(usage_guard.time, "monotonic", lambda: now[0])
    read_bill("s1", p, "image/jpeg", fn, "v2")
    now[0] += usage_guard._CACHE_TTL_SECONDS + 1
    read_bill("s1", p, "image/jpeg", fn, "v2")
    assert fn.calls == 2


# ── per-session limit ────────────────────────────────────────────────────
def test_a_session_over_its_hourly_limit_is_refused_before_any_model_call(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "session_reads_per_hour", 2)
    fn = Counter()
    for i in range(2):
        read_bill("s1", _image(tmp_path, f"{i}.jpg", JPG + bytes([i])), "image/jpeg", fn, "v2")
    with pytest.raises(UsageLimitError, match="2 bills"):
        read_bill("s1", _image(tmp_path, "x.jpg", JPG + b"9"), "image/jpeg", fn, "v2")
    assert fn.calls == 2
    # Someone else is not affected by it.
    read_bill("s2", _image(tmp_path, "y.jpg", JPG + b"8"), "image/jpeg", fn, "v2")


def test_a_cache_hit_does_not_use_up_the_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "session_reads_per_hour", 1)
    fn = Counter()
    p = _image(tmp_path, "a.jpg")
    for _ in range(5):
        read_bill("s1", p, "image/jpeg", fn, "v2")
    assert fn.calls == 1


def test_the_limit_frees_up_after_the_hour(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "session_reads_per_hour", 1)
    now = [1000.0]
    monkeypatch.setattr(usage_guard.time, "monotonic", lambda: now[0])
    fn = Counter()
    read_bill("s1", _image(tmp_path, "a.jpg"), "image/jpeg", fn, "v2")
    with pytest.raises(UsageLimitError):
        read_bill("s1", _image(tmp_path, "b.jpg", JPG + b"1"), "image/jpeg", fn, "v2")
    now[0] += 3601
    read_bill("s1", _image(tmp_path, "b.jpg", JPG + b"1"), "image/jpeg", fn, "v2")


def test_the_limit_can_be_switched_off(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "session_reads_per_hour", 0)
    fn = Counter()
    for i in range(30):
        read_bill("s1", _image(tmp_path, f"{i}.jpg", JPG + bytes([i])), "image/jpeg", fn, "v2")
    assert fn.calls == 30


def test_clearing_a_session_forgets_its_cache_and_count(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "session_reads_per_hour", 1)
    fn = Counter()
    p = _image(tmp_path, "a.jpg")
    read_bill("s1", p, "image/jpeg", fn, "v2")
    usage_guard.clear_session("s1")
    read_bill("s1", p, "image/jpeg", fn, "v2")  # not cached, and not over the limit
    assert fn.calls == 2


def test_extract_endpoint_answers_429_over_the_limit(monkeypatch):
    monkeypatch.setattr(settings, "session_reads_per_hour", 1)
    monkeypatch.setattr(bills_api, "extract_bill", Counter())

    def upload(data):
        r = client.post("/bills", files={"file": ("b.jpg", data, "image/jpeg")}, headers=A)
        return r.json()["bill_id"]

    assert client.post(f"/bills/{upload(JPG)}/extract", headers=A).status_code == 200
    r = client.post(f"/bills/{upload(JPG + b'1')}/extract", headers=A)
    assert r.status_code == 429 and "try again" in r.json()["detail"]


def test_pipeline_answers_429_over_the_limit(monkeypatch):
    monkeypatch.setattr(settings, "session_reads_per_hour", 1)
    monkeypatch.setattr(orchestrator, "extract_bill", Counter())
    monkeypatch.setattr("agents.grounding.get_llm", lambda *a, **k: (_ for _ in ()).throw(GeminiError("off")))

    def upload(data):
        return client.post("/bills", files={"file": ("b.jpg", data, "image/jpeg")}, headers=A).json()["bill_id"]

    assert client.post(f"/bills/{upload(JPG)}/analyse", headers=A).status_code == 200
    assert client.post(f"/bills/{upload(JPG + b'1')}/analyse", headers=A).status_code == 429


def test_delete_my_data_clears_the_cache(monkeypatch):
    fn = Counter()
    monkeypatch.setattr(bills_api, "extract_bill", fn)

    def read():
        bid = client.post("/bills", files={"file": ("b.jpg", JPG, "image/jpeg")}, headers=A).json()["bill_id"]
        assert client.post(f"/bills/{bid}/extract", headers=A).status_code == 200

    read()
    read()
    assert fn.calls == 1  # second upload of the same image came from the cache
    client.delete("/history", headers=A)
    read()
    assert fn.calls == 2


# ── daily model-call limit ───────────────────────────────────────────────
def test_the_daily_limit_stops_model_calls_and_resets_the_next_day(monkeypatch):
    monkeypatch.setattr(settings, "gemini_rpd", 2)
    monkeypatch.setattr(settings, "gemini_rpm", 100)
    gemini._reserve_call()
    gemini._reserve_call()
    with pytest.raises(GeminiError, match="daily rate limit of 2"):
        gemini._reserve_call()
    gemini._day_count["day"] = "1999-01-01"  # as if it were yesterday
    gemini._reserve_call()


def test_a_daily_limit_message_is_reported_as_rate_limited_by_the_pipeline():
    assert orchestrator._is_rate_limit(GeminiError("Gemini daily rate limit of 450 calls reached; try again tomorrow."))


# ── health, CORS, secrets ────────────────────────────────────────────────
def test_ready_check_reports_configuration_but_never_the_key(monkeypatch):
    monkeypatch.setattr(settings, "google_api_key", "secret-value-123")
    body = client.get("/health/ready").json()
    assert body["status"] == "ok" and body["model_key_configured"] is True
    assert "secret-value-123" not in str(body)


def test_several_frontend_origins_can_be_allowed(monkeypatch):
    monkeypatch.setattr(settings, "frontend_origin", "http://localhost:5173, https://billwakeel.example")
    assert main._allowed_origins() == ["http://localhost:5173", "https://billwakeel.example"]


_KEY_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z_\-]{35}"),            # Google API key
    re.compile(r"-----BEGIN (RSA |EC )?PRIVATE KEY-----"),
    # An env-style assignment of a long literal (not a placeholder, not code).
    re.compile(r"(?m)^\s*GOOGLE_API_KEY\s*=\s*[\"']?(?!your|<)[A-Za-z0-9_\-]{30,}[\"']?\s*$"),
]


def test_no_secrets_are_committed():
    root = Path(__file__).resolve().parents[2]
    try:
        files = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    assert ".env" not in files
    hits = []
    for name in files:
        path = root / name
        if path.suffix.lower() in {".jpg", ".jpeg", ".png", ".pdf", ".svg", ".ico", ".lock"} or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if any(p.search(text) for p in _KEY_PATTERNS):
            hits.append(name)
    assert hits == [], f"possible secret in: {hits}"
