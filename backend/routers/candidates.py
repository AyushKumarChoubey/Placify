from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.dependencies import require_recruiter
from backend.models import Resume, User
from backend.schemas.candidate import (
    CandidateDetail,
    CandidateList,
    CandidateOut,
)
from backend.services.skill_extractor import extract_skills, get_vocabulary

router = APIRouter(prefix="/candidates", tags=["candidates"])


def snippet(text: str, limit: int = 300) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "..."


@router.get("/categories", response_model=List[str])
def categories(
    user: User = Depends(require_recruiter), db: Session = Depends(get_db)
):
    rows = db.scalars(
        select(Resume.category)
        .where(Resume.consent_to_search.is_(True))
        .distinct()
        .order_by(Resume.category)
    ).all()
    return [c for c in rows if c]


@router.get("", response_model=CandidateList)
def search_candidates(
    q: str = "",
    category: str = "",
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=50),
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    query = select(Resume).where(Resume.consent_to_search.is_(True))

    category = category.strip()
    q = q.strip()

    if category and category != "All categories":
        query = query.where(Resume.category == category)

    if q:
        like = f"%{q}%"
        query = query.where(
            or_(Resume.text.ilike(like), Resume.category.ilike(like))
        )

    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(
        query.order_by(Resume.id)
        .offset((page - 1) * limit)
        .limit(limit)
    ).all()

    vocabulary = get_vocabulary(db)

    items = [
        CandidateOut(
            id=r.id,
            category=r.category or "Uncategorised",
            skills=sorted(extract_skills(r.text, vocabulary)),
            snippet=snippet(r.text),
        )
        for r in rows
    ]

    return CandidateList(total=total or 0, page=page, limit=limit, items=items)


@router.get("/{resume_id}", response_model=CandidateDetail)
def candidate_detail(
    resume_id: int,
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    resume = db.get(Resume, resume_id)
    if resume is None or not resume.consent_to_search:
        raise HTTPException(status_code=404, detail="Candidate not found.")

    return CandidateDetail(
        id=resume.id,
        category=resume.category or "Uncategorised",
        skills=sorted(extract_skills(resume.text, get_vocabulary(db))),
        snippet=snippet(resume.text),
        text=resume.text,
    )