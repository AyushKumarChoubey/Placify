from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.dependencies import require_recruiter
from backend.models import DemoResume, Resume, ResumeAccessEvent, User
from backend.schemas.candidate import (
    CandidateDetail,
    CandidateList,
    CandidateOut,
)
from backend.services.resume_consent import current_search_consent_clause
from backend.services.skill_extractor import extract_skills, get_vocabulary

router = APIRouter(prefix="/candidates", tags=["candidates"])


def snippet(text: str, limit: int = 300) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "..."


def _record_resume_access(
    db: Session, recruiter_id: int, resumes: list[Resume], action: str
) -> None:
    """Persist mandatory access audit records before returning resume data."""
    if not resumes:
        return

    try:
        db.add_all(
            [
                ResumeAccessEvent(
                    recruiter_id=recruiter_id,
                    resume_id=resume.id,
                    action=action,
                )
                for resume in resumes
            ]
        )
        db.commit()
    except Exception as error:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail="Resume access could not be audited; access was denied.",
        ) from error


@router.get("/categories", response_model=List[str])
def categories(
    user: User = Depends(require_recruiter), db: Session = Depends(get_db)
):
    rows = db.scalars(
        select(Resume.category)
        .where(current_search_consent_clause())
        .distinct()
        .order_by(Resume.category)
    ).all()
    return [c for c in rows if c]


@router.get("/demo/categories", response_model=List[str])
def demo_categories(
    user: User = Depends(require_recruiter), db: Session = Depends(get_db)
):
    rows = db.scalars(
        select(DemoResume.category).distinct().order_by(DemoResume.category)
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
    query = select(Resume).where(current_search_consent_clause())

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

    _record_resume_access(db, user.id, rows, "search_result")

    return CandidateList(total=total or 0, page=page, limit=limit, items=items)


@router.get("/demo", response_model=CandidateList)
def search_demo_resumes(
    q: str = "",
    category: str = "",
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=50),
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    query = select(DemoResume)
    category = category.strip()
    q = q.strip()

    if category and category != "All categories":
        query = query.where(DemoResume.category == category)

    if q:
        like = f"%{q}%"
        query = query.where(
            or_(DemoResume.text.ilike(like), DemoResume.category.ilike(like))
        )

    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(
        query.order_by(DemoResume.id)
        .offset((page - 1) * limit)
        .limit(limit)
    ).all()
    vocabulary = get_vocabulary(db)
    items = [
        CandidateOut(
            id=row.id,
            category=row.category or "Uncategorised",
            skills=sorted(extract_skills(row.text, vocabulary)),
            snippet=snippet(row.text),
        )
        for row in rows
    ]
    return CandidateList(total=total or 0, page=page, limit=limit, items=items)


@router.get("/demo/{resume_id}", response_model=CandidateDetail)
def demo_resume_detail(
    resume_id: int,
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    resume = db.get(DemoResume, resume_id)
    if resume is None:
        raise HTTPException(status_code=404, detail="Demo resume not found.")

    return CandidateDetail(
        id=resume.id,
        category=resume.category or "Uncategorised",
        skills=sorted(extract_skills(resume.text, get_vocabulary(db))),
        snippet=snippet(resume.text),
        text=resume.text,
    )


@router.get("/{resume_id}", response_model=CandidateDetail)
def candidate_detail(
    resume_id: int,
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    resume = db.scalar(
        select(Resume).where(
            Resume.id == resume_id,
            current_search_consent_clause(),
        )
    )
    if resume is None:
        raise HTTPException(status_code=404, detail="Candidate not found.")

    _record_resume_access(db, user.id, [resume], "detail_view")

    return CandidateDetail(
        id=resume.id,
        category=resume.category or "Uncategorised",
        skills=sorted(extract_skills(resume.text, get_vocabulary(db))),
        snippet=snippet(resume.text),
        text=resume.text,
    )
