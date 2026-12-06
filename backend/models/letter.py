"""Dispute letter request and response (SCRUM-38 contract, section 6.4)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

# "blunt" is shown to the user as "No More Mr. Nice Guy".
Tone = Literal["polite", "firm", "blunt"]


class LetterRequest(BaseModel):
    tone: Tone = "polite"


class LetterResponse(BaseModel):
    bill_id: str
    tone: Tone
    subject: str
    body: str
    cited_clause_ids: list[str]
    disclaimer: str
    prompt_version: str
    model: str
