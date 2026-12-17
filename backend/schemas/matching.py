from typing import List, Optional

from pydantic import BaseModel


class CandidateMatchItem(BaseModel):
    id: int
    category: str
    required_skill_coverage: Optional[int] = None
    preferred_skill_coverage: Optional[int] = None
    lexical_similarity: int
    matched_required_skills: List[str]
    missing_required_skills: List[str]
    matched_preferred_skills: List[str]
    missing_preferred_skills: List[str]
    candidate_experience_years: Optional[float] = None
    required_experience_years: Optional[float] = None
    experience_status: str
    candidate_education_level: Optional[str] = None
    required_education_level: Optional[str] = None
    education_requirement_type: Optional[str] = None
    education_status: str
    explanations: List[str]


class CandidateMatchList(BaseModel):
    total: int
    page: int
    limit: int
    ranking_method: str
    items: List[CandidateMatchItem]
