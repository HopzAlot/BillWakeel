"""Golden-set run of the whole pipeline (SCRUM-41).

Run from the repo root:
    python tests/eval/run_pipeline_eval.py

Uploads every bill in data/samples/ and calls POST /bills/{id}/analyse, the
same call the app makes, with the real model for extraction and for the
grounding wording. Each bill gets its own session (they belong to different
households, so they must not feed each other's anomaly history), an in-memory
database, and a temporary upload folder, so nothing is written to
data/billwakeel.db or data/uploads.

A bill "completes" when the call returns 200 and every step ends ``ok`` or
``skipped`` with a plain reason, with no manual step. A ``failed`` step, an
error status, or a ``skipped`` step with no reason does not count. If the
per-minute model limit is reached the script waits and retries, because that is
a pause, not a failure; each wait is listed in the results.

This measures completion only. Whether the extraction and the findings are
right is judged separately: findings are listed so each can be checked by hand
against the printed bill (see docs/eval/).

Saves a dated results file to docs/eval/.
"""

import sys
import tempfile
import time
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "backend"))

from dotenv import load_dotenv

load_dotenv(REPO_ROOT / ".env")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from agents.extraction import PROMPT_VERSION  # noqa: E402
from config import settings  # noqa: E402
from db import get_db, init_db  # noqa: E402
from main import app  # noqa: E402

SAMPLES_DIR = REPO_ROOT / "data" / "samples"
RESULTS_DIR = REPO_ROOT / "docs" / "eval"
CONTENT_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".pdf": "application/pdf"}
RATE_LIMIT_WAIT_SECONDS = 65
MAX_RATE_LIMIT_WAITS = 3


def _client() -> TestClient:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    init_db(bind=engine)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def _override():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override
    return TestClient(app)


def _samples() -> list[Path]:
    return sorted(p for p in SAMPLES_DIR.iterdir() if p.suffix.lower() in CONTENT_TYPES)


def _run_one(client: TestClient, image: Path) -> dict:
    headers = {"X-Session-Id": f"eval-{image.stem}"}
    upload = client.post(
        "/bills",
        files={"file": (image.name, image.read_bytes(), CONTENT_TYPES[image.suffix.lower()])},
        headers=headers,
    )
    if upload.status_code != 201:
        return {"name": image.stem, "http": upload.status_code, "error": upload.text[:200], "waits": 0}

    bill_id = upload.json()["bill_id"]
    waits = 0
    started = time.monotonic()
    while True:
        response = client.post(f"/bills/{bill_id}/analyse", headers=headers)
        if response.status_code == 429 and waits < MAX_RATE_LIMIT_WAITS:
            waits += 1
            time.sleep(RATE_LIMIT_WAIT_SECONDS)
            continue
        break
    seconds = round(time.monotonic() - started, 1)

    if response.status_code != 200:
        return {
            "name": image.stem, "http": response.status_code, "waits": waits,
            "seconds": seconds, "error": response.json().get("detail", response.text[:200]),
        }
    body = response.json()
    return {
        "name": image.stem,
        "http": 200,
        "waits": waits,
        "seconds": seconds,
        "steps": {s["name"]: (s["status"], s["detail"]) for s in body["steps"]},
        "findings": body["findings"]["findings"] if body["findings"] else None,
        "warnings": body["findings"]["warnings"] if body["findings"] else [],
        "anomalies": [a["kind"] for a in body["anomalies"]],
    }


def _completes(result: dict) -> bool:
    if result["http"] != 200:
        return False
    for status, detail in result["steps"].values():
        if status == "failed":
            return False
        if status == "skipped" and not detail:
            return False
    return True


def _describe(result: dict) -> str:
    if result["http"] != 200:
        return f"- {result['name']}: NOT COMPLETED, HTTP {result['http']}: {result.get('error', '')}"
    steps = ", ".join(f"{n} {s}" for n, (s, _) in result["steps"].items())
    line = f"- {result['name']}: {'completed' if _completes(result) else 'NOT COMPLETED'} ({steps})"
    for name, (status, detail) in result["steps"].items():
        if status != "ok" and detail:
            line += f"\n    - {name} {status}: {detail}"
    if result["findings"]:
        for f in result["findings"]:
            line += (
                f"\n    - finding: {f['charge_name']} billed {f['billed_amount_pkr']}, "
                f"expected {f['expected_amount_pkr']} ({f['clause_id']})"
            )
    elif result["findings"] is not None:
        line += "\n    - no findings"
    for warning in result["warnings"]:
        line += f"\n    - warning: {warning}"
    if result["anomalies"]:
        line += f"\n    - anomalies: {', '.join(result['anomalies'])}"
    if result["waits"]:
        line += f"\n    - waited {result['waits']} x {RATE_LIMIT_WAIT_SECONDS}s for the model's per-minute limit"
    return line


def main():
    with tempfile.TemporaryDirectory() as tmp:
        settings.upload_dir = tmp  # absolute, so it replaces the repo-relative default
        client = _client()
        results = []
        for image in _samples():
            print(f"Running {image.stem} ...", flush=True)
            result = _run_one(client, image)
            results.append(result)
            print(f"  {'completed' if _completes(result) else 'NOT COMPLETED'}", flush=True)

    done = sum(_completes(r) for r in results)
    checkable = [r for r in results if r["http"] == 200 and r["steps"]["grounding"][0] == "ok"]
    percent = round(100 * done / len(results))
    lines = [
        f"# Pipeline golden-set run — {date.today().isoformat()}",
        "",
        f"Extraction prompt version: {PROMPT_VERSION}",
        f"Model: {settings.gemini_model}",
        f"Scope: every bill in data/samples/ ({len(results)} bills)",
        "",
        "## Result",
        "",
        f"{done}/{len(results)} completed ({percent}%). Target: 90%.",
        f"{len(checkable)} bill(s) were checked against a tariff; the rest were skipped with a reason.",
        "",
        "A bill completes when /analyse returns 200 and no step failed or was skipped without a reason.",
        "It does not mean the extraction or the findings are right: check each listed finding by hand",
        "against the printed bill.",
        "",
        "## Per bill",
        "",
        *(_describe(r) for r in results),
        "",
    ]
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / f"{date.today().isoformat()}-pipeline.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n{done}/{len(results)} completed. Saved {path.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
