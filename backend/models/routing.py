"""Complaint destinations (SCRUM-40 contract, section 6.5). Owner: Baig.

Only details with an official source belong here. Leave a field empty
rather than guess an address, email or phone number.
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import BaseModel


class ComplaintDestination(BaseModel):
    provider: str
    office_name: str
    email: Optional[str] = None
    postal_address: Optional[str] = None
    phone: Optional[str] = None
    source_url: str  # official page the details came from
    verified_on: date
