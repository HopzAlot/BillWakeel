"""Pipeline orchestrator response (SCRUM-41 contract, section 6.7)."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from models.anomaly import AnomalyFlag
from models.bill import BillExtraction
from models.finding import FindingsResponse


class PipelineStep(BaseModel):
    name: Literal["extraction", "grounding", "guardrails", "anomaly"]
    status: Literal["ok", "failed", "skipped"]
    detail: Optional[str] = None  # plain-language reason when not "ok"


class PipelineResponse(BaseModel):
    bill_id: str
    steps: list[PipelineStep]
    extraction: BillExtraction
    findings: Optional[FindingsResponse] = None
    anomalies: list[AnomalyFlag] = Field(default_factory=list)
