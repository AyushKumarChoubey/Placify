from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ResumeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str = Field(default="", max_length=100)
    text: str = Field(min_length=1, max_length=200_000)

    @field_validator("text")
    @classmethod
    def text_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Resume text cannot be blank.")
        return value


class ResumeSummary(BaseModel):
    id: int
    category: str
    search_enabled: bool
    created_at: datetime


class ResumeDetail(ResumeSummary):
    text: str


class ResumeConsentPolicy(BaseModel):
    purpose: Literal["recruiter_search"]
    policy_version: str
    notice: str


class ResumeConsentGrant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed: Literal[True]
    policy_version: str = Field(min_length=1, max_length=64)


class ResumeConsentState(BaseModel):
    resume_id: int
    search_enabled: bool
    changed: bool
    policy_version: str
    notice: str


class ResumeConsentEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    resume_id: int
    event_type: Literal["granted", "revoked"]
    purpose: str
    policy_version: str
    actor_user_id: int | None
    occurred_at: datetime
