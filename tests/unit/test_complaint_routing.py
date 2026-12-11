# tests/unit/test_complaint_routing.py
"""SCRUM-40: complaint-destination endpoint and provider normalisation.

Edge cases the PR table covers (Brief B8, routing): unknown or unsupported
company, full company name, no verified email (disable mailto, offer copy),
and unverified rows are never served.
"""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import services.complaint_routing as routing
from main import app
from services.bill_to_tariff import normalize_provider

client = TestClient(app)

def _verified_row() -> dict:
    # A row that passed verification: source URL and date recorded, and only
    # the fields actually present on the official page.
    return {
        "provider": "IESCO",
        "office_name": "IESCO Head Office (template - replace with the real page)",
        "email": "helpdesk@iesco.com.pk",
        "postal_address": "Head Office address as printed on the official page",
        "phone": None,
        "source_url": "https://iesco.com.pk/contact-us",
        "verified_on": "2026-12-07",
    }


@pytest.fixture
def no_data(monkeypatch, tmp_path):
    """Point the loader at a missing file so no row can ever be served."""
    monkeypatch.setattr(routing, "_DATA_FILE", tmp_path / "missing.json")


def patch_data(monkeypatch, tmp_path, rows):
    path = tmp_path / "complaint_destinations.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    monkeypatch.setattr(routing, "_DATA_FILE", path)


# ------------------------------------------------------------- normalisation
@pytest.mark.parametrize(
    "raw, expected",
    [
        ("K-Electric", "K-Electric"),
        ("K-Electric Ltd", "K-Electric"),
        ("Karachi Electric & Water Supply", "K-Electric"),
        ("IESCO", "IESCO"),
        ("Islamabad Electric Supply Company", "IESCO"),
        ("LESCO", "LESCO"),
        ("Lahore Electric Supply", "LESCO"),
        ("SNGPL", "SNGPL"),
        ("Sui Northern Gas Pipeline Ltd", "SNGPL"),
        # As the company prints and the model reads it (sngpl_001 to sngpl_004):
        ("Sui Northern Gas Pipelines Limited", "SNGPL"),
        ("SUI NORTHERN GAS PIPELINES LIMITED", "SNGPL"),
        ("Sui Northern Gas", "SNGPL"),
        ("SSGC", "SSGC"),
        ("Sui Southern Gas Company", "SSGC"),
    ],
)
def test_normalize_provider(raw, expected):
    assert normalize_provider(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "Hazeco",           # supported DISCO, but no destination in the table
        "Unknown Company",  # unknown
        "SNGPL SSGC",       # ambiguous: two suppliers in one name
        "",                 # empty
        None,               # missing
    ],
)
def test_normalize_provider_unknown(raw):
    assert normalize_provider(raw) is None


# ----------------------------------------------------------- endpoint 404s
def test_unknown_provider_is_404(no_data):
    r = client.get("/complaint-destinations/Hazeco")
    assert r.status_code == 404


def test_no_data_file_is_404(no_data):
    r = client.get("/complaint-destinations/IESCO")
    assert r.status_code == 404
    assert "no verified" in r.json()["detail"].lower()


def test_unverified_template_row_is_404(monkeypatch, tmp_path):
    # The shipped template: every field empty. It must NOT be served.
    row = _verified_row()
    row["source_url"] = ""
    row["verified_on"] = None
    patch_data(monkeypatch, tmp_path, [row])
    assert client.get("/complaint-destinations/IESCO").status_code == 404


# ----------------------------------------------------------- endpoint 200
def test_verified_row_comes_back_by_full_company_name(monkeypatch, tmp_path):
    row = _verified_row()
    patch_data(monkeypatch, tmp_path, [row])
    r = client.get("/complaint-destinations/Islamabad Electric Supply Company")
    assert r.status_code == 200
    body = r.json()
    assert body["provider"] == "IESCO"
    assert body["email"] == row["email"]
    assert body["verified_on"] == "2026-12-07"
    assert body["phone"] is None  # not verified -> stays empty, not invented


def test_verified_row_with_omitted_optional_fields(monkeypatch, tmp_path):
    row = _verified_row()
    del row["email"], row["phone"], row["postal_address"]
    patch_data(monkeypatch, tmp_path, [row])
    r = client.get("/complaint-destinations/iesco")
    assert r.status_code == 200
    assert r.json()["email"] is None
    assert r.json()["postal_address"] is None
