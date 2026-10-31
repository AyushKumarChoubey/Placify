from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel

Status = Literal[
    "Applied", "Under review", "Interview", "Rejected", "Offer", "Withdrawn"
]


class ApplicationOut(BaseModel):
    id: int
    job_id: int
    title: str
    company: str
    status: str
    applied_at: Optional[datetime] = None


class ApplicationStatusUpdate(BaseModel):
    status: Status


class ApplicantOut(BaseModel):
    application_id: int
    seeker_id: int
    name: str
    email: str
    headline: str
    skills: str
    status: str
    applied_at: Optional[datetime] = None