"""SCRUM-42: session-scoped bills and the History view.

Covers B1's required tests (data survives an app restart, two sessions
cannot see each other, old databases upgrade) plus the edge cases from
Brief B8: two bills in one month, no history yet, missing/malformed
session header, and a save that fails halfway.

The database is a per-test in-memory SQLite handed to the app through
the ``get_db`` dependency override in conftest.py — no test touches
``data/billwakeel.db`` (B6).
"""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from db import Base, init_db

from main import app

FAKE_JPG = b"\xff\xd8\xff\xe0" + b"0" * 100

SESSION_A = {"X-Session-Id": "session-a"}
SESSION_B = {"X-Session-Id": "session-b"}


def _make_client():
    """A fresh TestClient — stands in for a second app process started
    against the same database."""
    return TestClient(app)


def _upload(client, session, name="bill.jpg"):
    response = client.post(
        "/bills",
        files={"file": (name, FAKE_JPG, "image/jpeg")},
        headers=session,
    )
    assert response.status_code == 201
    return response.json()["bill_id"]


_IESCO_B_B1A = {
    "utility": "electricity",
    "provider": "IESCO",
    "tariff_category": "B-1(a)",
    "sanctioned_load_kw": 10.0,
    "units_consumed": 1000,
    "charges": [
        {"name": "Cost of electricity", "amount_pkr": 26230.0},
        {"name": "Fixed charges", "amount_pkr": 1000.0},
    ],
}

# A K-Electric B-1(a) bill (no consumer-status split, so the energy and
# fixed charges are checked): energy is charged far above the engine's value
# (one finding), fixed is exact (no finding), and a "Neelum-Jhelum
# surcharge" line is not a charge the engine calculates, so it lands in a
# "not checked" warning (E1). No billing_month, so no QTA window applies.
_KE_B1A_SEED = {
    "utility": "electricity",
    "provider": "K-Electric",
    "tariff_category": "B-1(a)",
    "sanctioned_load_kw": 10.0,
    "units_consumed": 1000,
    "charges": [
        {"name": "Cost of electricity", "amount_pkr": 9999.0},  # finding
        {"name": "Fixed charges", "amount_pkr": 1000.0},  # exact engine value
        {"name": "Neelum-Jhelum surcharge", "amount_pkr": 12.0},  # unchecked
    ],
}


def _seed(client, session, body=None, run_findings=True):
    """Upload, save an extraction and (optionally) run a check; return the bill id.

    ``run_findings=False`` still saves the extraction — the bill is
    extracted-but-uncalculated. A truly unextracted bill is made with
    ``_upload`` directly.
    """
    bill_id = _upload(client, session)
    extraction = client.put(
        f"/bills/{bill_id}/extraction",
        json=body or _IESCO_B_B1A,
        headers=session,
    )
    assert extraction.status_code == 200
    if run_findings:
        findings = client.get(f"/bills/{bill_id}/findings", headers=session)
        assert findings.status_code == 200
    return bill_id


# ── History list ─────────────────────────────────────────────────────────
def test_history_is_empty_at_first(client):
    r = client.get("/history", headers=SESSION_A)
    assert r.status_code == 200
    assert r.json() == []


def test_history_shows_the_sessions_bills_newest_first(client):
    # Extract both bills but do not run the check, so no findings are
    # stored and the list's findings_count stays a clean zero.
    first = _seed(client, SESSION_A, run_findings=False)
    second = _seed(
        client,
        SESSION_A,
        body={**_IESCO_B_B1A, "units_consumed": 1500, "billing_month": "2026-08"},
        run_findings=False,
    )

    r = client.get("/history", headers=SESSION_A)
    assert r.status_code == 200
    bills = r.json()

    # Newest first: the bill uploaded second is listed first.
    assert [bill["bill_id"] for bill in bills] == [second, first]
    for bill in bills:
        assert bill["provider"] == "IESCO"
        assert bill["utility"] == "electricity"
        assert bill["findings_count"] == 0
        # The generated on-disk name, never the user's original upload name
        assert bill["filename"].startswith(bill["bill_id"])
    assert bills[0]["units_consumed"] == 1500.0
    assert bills[0]["billing_month"] == "2026-08"


def test_history_filters_by_utility(client):
    _seed(client, SESSION_A)
    assert client.get("/history", headers=SESSION_A, params={"utility": "gas"}).json() == []
    assert len(client.get("/history", headers=SESSION_A).json()) == 1


def test_two_bills_in_one_month_both_show(client):
    a = _seed(client, SESSION_A)
    b = _seed(client, SESSION_A)
    bills = client.get("/history", headers=SESSION_A).json()
    assert {row["bill_id"] for row in bills} == {a, b}


def test_unextracted_bill_lists_with_null_fields(client):
    bill_id = _upload(client, SESSION_A)  # uploaded, not yet extracted
    bill = client.get("/history", headers=SESSION_A).json()[0]
    assert bill["bill_id"] == bill_id
    assert bill["provider"] is None
    assert bill["billing_month"] is None
    assert bill["findings_count"] == 0


# ── History detail: findings AND warnings ────────────────────────────────
def test_history_detail_returns_extraction_findings_and_warnings(client):
    bill_id = _seed(client, SESSION_A, body=_KE_B1A_SEED)

    r = client.get(f"/history/{bill_id}", headers=SESSION_A)
    assert r.status_code == 200
    data = r.json()
    assert data["extraction"]["units_consumed"] == 1000.0
    assert len(data["findings"]) == 1
    assert data["findings"][0]["charge_name"] == "Cost of electricity"
    assert data["findings"][0]["clause_text"]
    # The surcharge line is not a charge the engine calculates, so it is
    # named in a "not checked" warning — and that warning is stored with
    # the bill, never hidden (E1).
    assert any("not checked" in warning for warning in data["warnings"])


def test_history_detail_404s_for_unextracted_bill(client):
    bill_id = _upload(client, SESSION_A)  # uploaded, not yet extracted
    assert client.get(f"/history/{bill_id}", headers=SESSION_A).status_code == 404


def test_history_detail_404s_for_unknown_bill(client):
    assert client.get("/history/does-not-exist", headers=SESSION_A).status_code == 404


# ── Session isolation: two sessions cannot see each other ──────────────
def test_other_sessions_bill_is_invisible(client):
    foreign = _seed(client, SESSION_A)

    # Every bill endpoint that takes a bill_id: same id, wrong session -> 404
    assert client.get(f"/bills/{foreign}/findings", headers=SESSION_B).status_code == 404
    assert (
        client.put(
            f"/bills/{foreign}/extraction", json=_IESCO_B_B1A, headers=SESSION_B
        ).status_code
        == 404
    )
    assert client.get(f"/history/{foreign}", headers=SESSION_B).status_code == 404
    assert client.get("/history", headers=SESSION_B).json() == []


def test_two_sessions_keep_their_own_lists(client):
    a = _seed(client, SESSION_A)
    b = _seed(client, SESSION_B)

    bills_a = client.get("/history", headers=SESSION_A).json()
    bills_b = client.get("/history", headers=SESSION_B).json()

    assert [row["bill_id"] for row in bills_a] == [a]
    assert [row["bill_id"] for row in bills_b] == [b]


def test_missing_session_header_gets_an_empty_view(client):
    _seed(client, SESSION_A)
    # No header at all: its own anonymous bucket, not session-a's data.
    assert client.get("/history").json() == []
    assert client.get("/history/some-bill").status_code == 404


def test_malformed_session_header_is_treated_as_missing(client):
    _seed(client, SESSION_A)
    r = client.get("/history", headers={"X-Session-Id": "   "})
    assert r.status_code == 200
    assert r.json() == []


# ── Data survives an app restart ────────────────────────────────────────
def test_history_survives_an_app_restart(client):
    bill_id = _seed(client, SESSION_A)

    # A new process: the same dependency override (same database), a new client.
    fresh_client = _make_client()
    r = fresh_client.get("/history", headers=SESSION_A)
    assert [row["bill_id"] for row in r.json()] == [bill_id]
    assert (
        fresh_client.get(f"/history/{bill_id}", headers=SESSION_A).status_code
        == 200
    )


# ── A failed save never records a half-check ────────────────────────────
def test_findings_failure_saves_nothing(client, monkeypatch):
    """If saving findings fails after the check succeeded, no stale or
    partial results are recorded: the bill was extracted (so the detail
    still 200s) but it has no findings and no warnings."""
    bill_id = _seed(client, SESSION_A, run_findings=False)

    def _fail(*args, **kwargs):
        raise RuntimeError("disk full")

    from api import bills as bills_api

    monkeypatch.setattr(bills_api, "save_findings", _fail)

    # A client that turns the endpoint error into a 500 instead of
    # re-raising it, so we can assert on the status.
    failing_client = TestClient(app, raise_server_exceptions=False)

    assert (
        failing_client.get(f"/bills/{bill_id}/findings", headers=SESSION_A).status_code
        == 500
    )
    detail = failing_client.get(f"/history/{bill_id}", headers=SESSION_A)
    assert detail.status_code == 200
    assert detail.json()["findings"] == []
    assert detail.json()["warnings"] == []
    assert (
        failing_client.get("/history", headers=SESSION_A).json()[0]["findings_count"]
        == 0
    )


# ── Old database upgrade (Brief B1 step 1) ─────────────────────────────
def test_init_db_upgrades_a_pre_sprint3_database(tmp_path):
    """A database created before SCRUM-42 (no session_id/created_at) is
    upgraded in place: columns appear, legacy rows get "" so they stay
    hidden from every real session, and running the upgrade twice is a no-op.
    """
    db_file = tmp_path / "legacy.db"

    # Build the pre-SCRUM-42 schema by hand: the tables as they were after
    # SCRUM-33 + the warnings migration, but without session_id/created_at.
    with sqlite3.connect(db_file) as conn:
        conn.executescript(
            """
            CREATE TABLE bills (
                bill_id VARCHAR(255) NOT NULL PRIMARY KEY,
                filename VARCHAR(255) NOT NULL,
                content_type VARCHAR(255) NOT NULL,
                size_bytes INTEGER NOT NULL,
                file_path TEXT NOT NULL,
                extraction JSON,
                warnings JSON NOT NULL DEFAULT '[]'
            );
            CREATE TABLE findings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bill_id VARCHAR(255) NOT NULL REFERENCES bills(bill_id)
            );
            """
        )
        conn.execute(
            "INSERT INTO bills (bill_id, filename, content_type, size_bytes, file_path) "
            "VALUES ('legacy-bill', 'legacy-bill.jpg', 'image/jpeg', 100, 'x')"
        )

    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    init_db(bind=engine)
    init_db(bind=engine)  # idempotent: a second run must not fail

    with sqlite3.connect(db_file) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(bills)")}
        assert {"session_id", "created_at"} <= columns
        session_id, created_at = conn.execute(
            "SELECT session_id, created_at FROM bills WHERE bill_id = 'legacy-bill'"
        ).fetchone()
        assert session_id == ""
        assert created_at is not None  # backfilled to the upgrade time

    engine.dispose()

    # And the app's view of that database hides the legacy bill from a
    # real session: "" is reserved, so no user ever sees pre-session bills.
    TestSession = _fresh_session(engine)
    with TestSession() as session:
        from crud.bills import get_bill, list_bills_for_session

        assert get_bill(session, "legacy-bill", "session-a") is None
        assert list_bills_for_session(session, "session-a") == []


def _fresh_session(engine):
    from sqlalchemy.orm import sessionmaker

    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture
def client():
    """A client with no autouse override of its own; the module-scoped
    in-memory database from conftest.py is shared by every test in this
    file, so isolation tests see exactly what the app would.

    conftest.py's ``db_override`` fixture is autouse and already active.
    """
    return TestClient(app)


# ── Review fixes: blank session and stale findings ──────────────────────
def test_upload_without_a_session_header_is_rejected(client):
    r = client.post(
        "/bills", files={"file": ("bill.jpg", FAKE_JPG, "image/jpeg")}
    )
    assert r.status_code == 400


def test_editing_the_extraction_clears_the_old_findings(client):
    bill_id = _seed(client, SESSION_A, body=_KE_B1A_SEED)
    before = client.get(f"/history/{bill_id}", headers=SESSION_A).json()
    assert before["findings"] and before["warnings"]

    r = client.put(
        f"/bills/{bill_id}/extraction", json=_KE_B1A_SEED, headers=SESSION_A
    )
    assert r.status_code == 200
    after = client.get(f"/history/{bill_id}", headers=SESSION_A).json()
    assert after["findings"] == []
    assert after["warnings"] == []
