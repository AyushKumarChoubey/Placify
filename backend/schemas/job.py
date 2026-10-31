from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class JobCreate(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    company: str = Field(min_length=1, max_length=500)
    location: str = Field(min_length=1)
    job_type: Literal[
        "Full-time", "Internship", "Part-time", "Contract", "Remote"
    ] = "Full-time"
    skills: str = Field(min_length=1)
    description: str = Field(min_length=1)


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    recruiter_id: Optional[int] = None
    source: str
    title: str
    company: str
    location: str
    job_type: Optional[str] = None
    skills: str
    description: str
    experience: Optional[str] = None
    education: Optional[str] = None
    pay: Optional[str] = None
    industry: Optional[str] = None
    created_at: Optional[datetime] = None


class JobList(BaseModel):
    total: int
    page: int
    limit: int
    items: List[JobOut]