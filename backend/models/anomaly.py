"""Anomaly flags (SCRUM-37 contract, section 6.2 of the Sprint 3 brief).

Owner: Swati. The detection function `detect_anomalies(current, history)`
lives in the Anomaly Agent; only the output shape is fixed here.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel


class AnomalyFlag(BaseModel):
    kind: Literal[
        "consumption_spike", "amount_spike", "estimated_reading", "low_bill", "consumption_drop"
    ]
    billing_month: Optional[str] = None
    observed: Optional[float] = None
    baseline: Optional[float] = None
    explanation: str
