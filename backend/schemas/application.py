from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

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
    status_history: List["ApplicationStatusEventOut"] = Field(default_factory=list)


class ApplicationStatusEventOut(BaseModel):
    from_status: Optional[str] = None
    to_status: str
    actor_role: str
    occurred_at: Optional[datetime] = None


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
    status_history: List[ApplicationStatusEventOut] = Field(default_factory=list)


class ApplicantList(BaseModel):
    total: int
    page: int
    limit: int
    status_counts: dict[str, int]
    items: List[ApplicantOut]
