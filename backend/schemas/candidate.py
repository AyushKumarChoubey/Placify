from typing import List

from pydantic import BaseModel


class CandidateOut(BaseModel):
    id: int
    category: str
    skills: List[str]
    snippet: str


class CandidateDetail(CandidateOut):
    text: str


class CandidateList(BaseModel):
    total: int
    page: int
    limit: int
    items: List[CandidateOut]