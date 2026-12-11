"""Seed a demo account: six months of bill history for one session (SCRUM-49).

    python scripts/seed_demo.py                      # local backend on :8000
    python scripts/seed_demo.py --api https://your-backend.example --session demo-account

Then, in the browser console of the frontend, once:

    localStorage.setItem("billwakeel.session", "demo-account"); location.reload()

and the History page shows the account. The history is SYNTHETIC: it is built
from the three real IESCO sample bills with the billing month, units and amount
changed so the chart has a trend. Say so if asked. It is sent to the API like any
other bill (nothing is written to the database directly), so it also exercises the
real path, and "Delete all my data" removes it.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLES = REPO_ROOT / "data" / "samples"
TINY_IMAGE = b"\xff\xd8\xff\xe0" + b"0" * 60  # the image is never read: values are sent directly

# (billing month, units, amount payable by the due date)
MONTHS = [
    ("2025-12", 160, 6500.0),
    ("2026-01", 181, 7626.0),
    ("2026-02", 150, 6100.0),
    ("2026-03", 210, 9100.0),
    ("2026-04", 323, 15128.0),
    ("2026-05", 260, 11800.0),
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed a demo account's bill history.")
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--session", default="demo-account")
    args = parser.parse_args()

    base = json.loads((SAMPLES / "iesco_003.json").read_text(encoding="utf-8"))
    headers = {"X-Session-Id": args.session}
    client = httpx.Client(base_url=args.api, headers=headers, timeout=120)

    for month, units, payable in MONTHS:
        bill = client.post("/bills", files={"file": ("demo.jpg", TINY_IMAGE, "image/jpeg")})
        bill.raise_for_status()
        bill_id = bill.json()["bill_id"]
        extraction = {**base, "billing_month": month, "units_consumed": units, "total_payable_by_due_date": payable}
        client.put(f"/bills/{bill_id}/extraction", json=extraction).raise_for_status()
        client.post(f"/bills/{bill_id}/analyse").raise_for_status()
        print(f"seeded {month}: {units} units, Rs {payable:,.0f}")

    count = len(client.get("/history").json())
    print(f"\n{count} bills in session '{args.session}'.")
    print('In the browser console:  localStorage.setItem("billwakeel.session", "' + args.session + '"); location.reload()')


if __name__ == "__main__":
    main()
