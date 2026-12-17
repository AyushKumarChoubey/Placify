from typing import List

from pydantic import BaseModel


class CandidateSearchItem(BaseModel):
    id: int
    category: str
    skills: List[str]


class CandidateDetail(CandidateSearchItem):
    snippet: str
    text: str


class CandidateList(BaseModel):
    total: int
    page: int
    limit: int
    items: List[CandidateSearchItem]
