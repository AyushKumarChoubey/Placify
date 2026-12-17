from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class AnalysisRequest(BaseModel):
    resume_text: str = Field(min_length=1)
    job_text: str = Field(min_length=1)
    required_skills: Optional[str] = None  # comma-separated
    job_id: Optional[int] = None


class ResumeProfileOut(BaseModel):
    skills: List[str] = Field(default_factory=list)
    skill_groups: Dict[str, List[str]] = Field(default_factory=dict)
    experience_years: Optional[float] = None
    experience: List[str] = Field(default_factory=list)
    education_levels: List[str] = Field(default_factory=list)
    education: List[str] = Field(default_factory=list)
    certifications: List[str] = Field(default_factory=list)
    projects: List[str] = Field(default_factory=list)
    achievements: List[str] = Field(default_factory=list)


class JobProfileOut(BaseModel):
    required_skills: List[str] = Field(default_factory=list)
    preferred_skills: List[str] = Field(default_factory=list)
    technologies: List[str] = Field(default_factory=list)
    required_experience_years: Optional[float] = None
    required_education_level: Optional[str] = None
    education_requirement_type: Optional[str] = None
    responsibilities: List[str] = Field(default_factory=list)


class AnalysisResult(BaseModel):
    score: int                 # keyword-overlap percentage
    similarity: int            # TF-IDF text similarity percentage
    matched: List[str]
    missing: List[str]
    resume_skills: List[str]
    job_skills: List[str]
    required_skill_coverage: Optional[int] = None
    preferred_skill_coverage: Optional[int] = None
    required_skills: List[str] = Field(default_factory=list)
    preferred_skills: List[str] = Field(default_factory=list)
    matched_required_skills: List[str] = Field(default_factory=list)
    missing_required_skills: List[str] = Field(default_factory=list)
    matched_preferred_skills: List[str] = Field(default_factory=list)
    missing_preferred_skills: List[str] = Field(default_factory=list)
    candidate_experience_years: Optional[float] = None
    required_experience_years: Optional[float] = None
    experience_status: str = "not_required"
    candidate_education_level: Optional[str] = None
    required_education_level: Optional[str] = None
    education_status: str = "not_required"
    education_requirement_type: Optional[str] = None
    lexical_similarity: int = 0
    explanations: List[str] = Field(default_factory=list)
    resume_profile: ResumeProfileOut = Field(default_factory=ResumeProfileOut)
    job_profile: JobProfileOut = Field(default_factory=JobProfileOut)


class AnalysisHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: Optional[int] = None
    score: int
    matched: List[str]
    missing: List[str]
    created_at: Optional[datetime] = None
