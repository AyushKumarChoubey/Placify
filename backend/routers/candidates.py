from datetime import datetime, timezone
from typing import Annotated, List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.dependencies import require_recruiter
from backend.models import DemoResume, Resume, User
from backend.schemas.candidate import (
    CandidateDetail,
    CandidateList,
    CandidateSearchItem,
)
from backend.services.resume_consent import current_search_consent_clause
from backend.services.resume_access import record_resume_access
from backend.services.resume_encryption import (
    decrypt_resume_text,
    EncryptedData,
    EncryptionError,
)
from backend.services.skill_extractor import extract_skills, get_vocabulary

router = APIRouter(prefix="/candidates", tags=["candidates"])
MAX_SKILL_FILTERS = 10
SKILL_MATCH_MODES = {"all", "any"}
SEARCH_SORTS = {"relevance", "newest"}


def snippet(text: str, limit: int = 300) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "..."


def _get_decrypted_text(resume: Resume | DemoResume) -> str:
    """Get decrypted resume text, falling back to legacy plaintext field."""
    if isinstance(resume, Resume) and resume.ciphertext and resume.wrapped_dek:
        try:
            encrypted = EncryptedData(
                ciphertext=resume.ciphertext,
                wrapped_dek=resume.wrapped_dek,
                dek_nonce=resume.dek_nonce or "",
                kek_nonce=resume.kek_nonce or "",
                kek_id=resume.kek_id or "v1",
                version=resume.version or 1,
            )
            return decrypt_resume_text(encrypted, resume.id)
        except EncryptionError:
            # Fall through to legacy field
            pass
    # Fallback to legacy plaintext (for migration period or demo resumes)
    return resume.text


def _normalise_skill_filters(
    skills: list[str] | None, vocabulary: list[str]
) -> list[str]:
    canonical = {
        name.strip().casefold(): name.strip()
        for name in vocabulary
        if name and name.strip()
    }
    requested = []
    unknown = []
    seen = set()
    for raw_skill in skills or []:
        name = raw_skill.strip()
        if not name:
            continue
        known_name = canonical.get(name.casefold())
        if known_name is None:
            unknown.append(name)
        elif known_name.casefold() not in seen:
            requested.append(known_name)
            seen.add(known_name.casefold())

    if unknown:
        raise HTTPException(
            status_code=422,
            detail="Unsupported skill filter(s): " + ", ".join(unknown),
        )
    if len(requested) > MAX_SKILL_FILTERS:
        raise HTTPException(
            status_code=422,
            detail=f"Select no more than {MAX_SKILL_FILTERS} skills.",
        )
    return requested


def _created_timestamp(row) -> float:
    created_at = getattr(row, "created_at", None) or getattr(
        row, "imported_at", None
    )
    if not isinstance(created_at, datetime):
        return 0.0
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return created_at.timestamp()


def _search_page(
    rows,
    *,
    q: str,
    skills: list[str],
    skill_match: str,
    sort: str,
    vocabulary: list[str],
    page: int,
    limit: int,
):
    query_text = q.casefold().strip()
    selected_skills = {skill.casefold() for skill in skills}
    matches = []

    for row in rows:
        resume_text = _get_decrypted_text(row)
        found_skills = extract_skills(resume_text, vocabulary)
        found_normalised = {skill.casefold() for skill in found_skills}
        matched_skills = selected_skills & found_normalised

        if selected_skills:
            if skill_match == "all" and matched_skills != selected_skills:
                continue
            if skill_match == "any" and not matched_skills:
                continue

        text_match = bool(query_text and query_text in (resume_text or "").casefold())
        category_match = bool(
            query_text and query_text in (row.category or "").casefold()
        )
        matches.append(
            (row, found_skills, matched_skills, text_match, category_match)
        )

    if sort == "newest":
        matches.sort(key=lambda item: (-_created_timestamp(item[0]), item[0].id))
    else:
        matches.sort(
            key=lambda item: (
                -len(item[2]),
                -int(item[3]),
                -int(item[4]),
                -_created_timestamp(item[0]),
                item[0].id,
            )
        )

    total = len(matches)
    page_matches = matches[(page - 1) * limit : page * limit]
    items = [
        CandidateSearchItem(
            id=row.id,
            category=row.category or "Uncategorised",
            skills=sorted(found_skills),
        )
        for row, found_skills, _, _, _ in page_matches
    ]
    return (
        CandidateList(total=total, page=page, limit=limit, items=items),
        [row for row, _, _, _, _ in page_matches],
    )


def _validate_search_options(skill_match: str, sort: str) -> None:
    if skill_match not in SKILL_MATCH_MODES:
        raise HTTPException(
            status_code=422, detail="skill_match must be 'all' or 'any'."
        )
    if sort not in SEARCH_SORTS:
        raise HTTPException(
            status_code=422, detail="sort must be 'relevance' or 'newest'."
        )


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
    skills: Annotated[List[str] | None, Query()] = None,
    skill_match: str = "all",
    sort: str = "relevance",
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    _validate_search_options(skill_match, sort)
    vocabulary = get_vocabulary(db)
    selected_skills = _normalise_skill_filters(skills, vocabulary)
    query = select(Resume).where(current_search_consent_clause())

    category = category.strip()
    q = q.strip()

    if category and category != "All categories":
        query = query.where(Resume.category == category)

    # Note: For text search on encrypted data, we fetch all consented resumes
    # and filter in Python after decryption. This is a migration limitation.
    # A future enhancement would add searchable encryption or FTS columns.

    rows = db.scalars(query.order_by(Resume.id)).all()
    result, page_rows = _search_page(
        rows,
        q=q,
        skills=selected_skills,
        skill_match=skill_match,
        sort=sort,
        vocabulary=vocabulary,
        page=page,
        limit=limit,
    )
    record_resume_access(db, user.id, page_rows, "search_result")
    return result


@router.get("/demo", response_model=CandidateList)
def search_demo_resumes(
    q: str = "",
    category: str = "",
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=50),
    skills: Annotated[List[str] | None, Query()] = None,
    skill_match: str = "all",
    sort: str = "relevance",
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    _validate_search_options(skill_match, sort)
    vocabulary = get_vocabulary(db)
    selected_skills = _normalise_skill_filters(skills, vocabulary)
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

    rows = db.scalars(query.order_by(DemoResume.id)).all()
    result, _ = _search_page(
        rows,
        q=q,
        skills=selected_skills,
        skill_match=skill_match,
        sort=sort,
        vocabulary=vocabulary,
        page=page,
        limit=limit,
    )
    return result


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

    record_resume_access(db, user.id, [resume], "detail_view")

    resume_text = _get_decrypted_text(resume)
    return CandidateDetail(
        id=resume.id,
        category=resume.category or "Uncategorised",
        skills=sorted(extract_skills(resume_text, get_vocabulary(db))),
        snippet=snippet(resume_text),
        text=resume_text,
    )
