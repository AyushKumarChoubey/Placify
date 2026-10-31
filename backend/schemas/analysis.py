from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class AnalysisRequest(BaseModel):
    resume_text: str = Field(min_length=1)
    job_text: str = Field(min_length=1)
    required_skills: Optional[str] = None  # comma-separated
    job_id: Optional[int] = None


class AnalysisResult(BaseModel):
    score: int                 # keyword-overlap percentage
    similarity: int            # TF-IDF text similarity percentage
    matched: List[str]
    missing: List[str]
    resume_skills: List[str]
    job_skills: List[str]


class AnalysisHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: Optional[int] = None
    score: int
    matched: List[str]
    missing: List[str]
    created_at: Optional[datetime] = None