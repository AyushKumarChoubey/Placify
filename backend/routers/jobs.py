from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, exists, func, or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.dependencies import require_recruiter
from backend.models import Application, ApplicationStatusEvent, Job, Resume, SeekerProfile, User
from backend.schemas.application import (
    ApplicantList,
    ApplicantOut,
    ApplicationStatusEventOut,
)
from backend.schemas.job import JobCreate, JobList, JobOut, JobStatusUpdate, JobUpdate
from backend.schemas.matching import CandidateMatchItem, CandidateMatchList
from backend.services.resume_access import record_resume_access
from backend.services.resume_consent import current_search_consent_clause
from backend.services.resume_intelligence import build_resume_job_match, match_sort_key
from backend.services.skill_extractor import get_vocabulary

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("", response_model=JobList)
def search_jobs(
    q: str = "",
    location: str = "",
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
):
    query = select(Job).where(Job.status == "Published")

    q = q.strip()
    location = location.strip()

    if q:
        like = f"%{q}%"
        query = query.where(
            or_(
                Job.title.ilike(like),
                Job.company.ilike(like),
                Job.skills.ilike(like),
                Job.description.ilike(like),
                Job.industry.ilike(like),
            )
        )

    if location:
        query = query.where(Job.location.ilike(f"%{location}%"))

    total = db.scalar(select(func.count()).select_from(query.subquery()))

    # Recruiter-posted jobs first ("posted" sorts after "naukri_csv"), newest first
    items = db.scalars(
        query.order_by(Job.source.desc(), Job.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
    ).all()

    return JobList(total=total or 0, page=page, limit=limit, items=items)


@router.get("/mine", response_model=List[JobOut])
def my_jobs(
    user: User = Depends(require_recruiter), db: Session = Depends(get_db)
):
    return db.scalars(
        select(Job)
        .where(Job.recruiter_id == user.id)
        .order_by(Job.id.desc())
    ).all()


@router.get("/{job_id}/candidate-matches", response_model=CandidateMatchList)
def match_candidates_to_job(
    job_id: int,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=50),
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    """Rank currently opted-in real resumes against one recruiter's job.

    The response contains extracted requirement metadata only. Recruiters use
    the existing candidate detail route to explicitly load resume text.
    """
    job = db.scalar(
        select(Job).where(Job.id == job_id, Job.recruiter_id == user.id)
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")

    vocabulary = get_vocabulary(db)
    resumes = db.scalars(
        select(Resume)
        .where(current_search_consent_clause())
        .order_by(Resume.id)
        .execution_options(stream_results=True)
    ).yield_per(200)

    ranked = []
    for resume in resumes:
        match = build_resume_job_match(
            resume.text,
            job.description,
            job_skills=job.skills,
            job_experience=job.experience or "",
            job_education=job.education or "",
            vocabulary=vocabulary,
        )
        ranked.append((resume, match))

    ranked.sort(key=lambda pair: (*match_sort_key(pair[1]), pair[0].id))
    total = len(ranked)
    page_rows = ranked[(page - 1) * limit : page * limit]
    items = [
        CandidateMatchItem(
            id=resume.id,
            category=resume.category or "Uncategorised",
            required_skill_coverage=match["required_skill_coverage"],
            preferred_skill_coverage=match["preferred_skill_coverage"],
            lexical_similarity=match["lexical_similarity"],
            matched_required_skills=match["matched_required_skills"],
            missing_required_skills=match["missing_required_skills"],
            matched_preferred_skills=match["matched_preferred_skills"],
            missing_preferred_skills=match["missing_preferred_skills"],
            candidate_experience_years=match["candidate_experience_years"],
            required_experience_years=match["required_experience_years"],
            experience_status=match["experience_status"],
            candidate_education_level=match["candidate_education_level"],
            required_education_level=match["required_education_level"],
            education_requirement_type=match["education_requirement_type"],
            education_status=match["education_status"],
            explanations=match["explanations"],
        )
        for resume, match in page_rows
    ]
    # Construct the in-memory response before the audit commit expires ORM
    # instances. Nothing is returned unless the mandatory audit write commits.
    record_resume_access(db, user.id, [resume for resume, _ in page_rows], "search_result")
    return CandidateMatchList(
        total=total,
        page=page,
        limit=limit,
        ranking_method=(
            "Required skill coverage, preferred skill coverage, then lexical "
            "TF-IDF similarity; missing experience and education evidence do not lower rank."
        ),
        items=items,
    )


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: int, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None or job.status != "Published":
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@router.post("", response_model=JobOut, status_code=201)
def create_job(
    payload: JobCreate,
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    job = Job(
        recruiter_id=user.id,
        source="posted",
        title=payload.title.strip(),
        company=payload.company.strip(),
        location=payload.location.strip(),
        job_type=payload.job_type,
        skills=payload.skills.strip(),
        description=payload.description.strip(),
        status=payload.status,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def _owned_job(job_id: int, user: User, db: Session) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.recruiter_id != user.id:
        raise HTTPException(
            status_code=403, detail="You can only manage your own listings."
        )
    return job


@router.patch("/{job_id}", response_model=JobOut)
def edit_job(
    job_id: int,
    payload: JobUpdate,
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    job = _owned_job(job_id, user, db)
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="Provide at least one field to update.")
    if any(
        value is None or (isinstance(value, str) and not value.strip())
        for value in changes.values()
    ):
        raise HTTPException(
            status_code=422, detail="Updated listing fields cannot be empty."
        )
    for field, value in changes.items():
        setattr(job, field, value.strip() if isinstance(value, str) else value)
    db.commit()
    db.refresh(job)
    return job


@router.patch("/{job_id}/status", response_model=JobOut)
def update_job_status(
    job_id: int,
    payload: JobStatusUpdate,
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    job = _owned_job(job_id, user, db)
    allowed = {
        "Draft": {"Published"},
        "Published": {"Closed"},
        "Closed": {"Published"},
    }
    if payload.status != job.status and payload.status not in allowed.get(job.status, set()):
        raise HTTPException(
            status_code=409,
            detail=f"Cannot change a {job.status.lower()} listing to {payload.status.lower()}.",
        )
    if payload.status != job.status:
        try:
            result = db.execute(
                update(Job)
                .where(Job.id == job.id, Job.status == job.status)
                .values(status=payload.status)
                .execution_options(synchronize_session=False)
            )
        except SQLAlchemyError:
            db.rollback()
            raise HTTPException(
                status_code=503,
                detail="The listing changed concurrently. Refresh and try again.",
            )
        if result.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail="Listing status changed concurrently. Refresh and try again.",
            )
        try:
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            raise HTTPException(
                status_code=503,
                detail="The listing status could not be saved. Please try again.",
            )
        db.expire(job)
        db.refresh(job)
    return job


@router.delete("/{job_id}", status_code=204)
def delete_job(
    job_id: int,
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    job = _owned_job(job_id, user, db)
    if job.status == "Published":
        raise HTTPException(
            status_code=409,
            detail="Close the listing before deleting it. Applications are preserved.",
        )
    application_count = db.scalar(
        select(func.count()).select_from(Application).where(Application.job_id == job_id)
    )
    if application_count:
        raise HTTPException(
            status_code=409,
            detail="This listing has applications and cannot be deleted. Close it instead.",
        )
    safe_to_delete = delete(Job).where(
        Job.id == job_id,
        Job.recruiter_id == user.id,
        Job.status.in_(["Draft", "Closed"]),
        ~exists(select(Application.id).where(Application.job_id == job_id)),
    )
    try:
        result = db.execute(safe_to_delete)
        if result.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail="Listing state changed or applications were added. Refresh and try again.",
            )
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="This listing has related records and cannot be deleted.",
        )


@router.get("/{job_id}/applicants", response_model=ApplicantList)
def job_applicants(
    job_id: int,
    status: Optional[Literal[
        "Applied", "Under review", "Interview", "Rejected", "Offer", "Withdrawn"
    ]] = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    _owned_job(job_id, user, db)

    counts_query = (
        select(Application.status, func.count())
        .where(Application.job_id == job_id)
        .group_by(Application.status)
    )
    status_counts = {name: 0 for name in (
        "Applied", "Under review", "Interview", "Rejected", "Offer", "Withdrawn"
    )}
    status_counts.update({name: count for name, count in db.execute(counts_query).all()})

    query = (
        select(Application, User, SeekerProfile)
        .join(User, User.id == Application.seeker_id)
        .outerjoin(SeekerProfile, SeekerProfile.user_id == User.id)
        .where(Application.job_id == job_id)
    )
    count_query = select(func.count()).select_from(Application).where(
        Application.job_id == job_id
    )
    if status:
        query = query.where(Application.status == status)
        count_query = count_query.where(Application.status == status)
    total = db.scalar(count_query) or 0

    rows = db.execute(
        query
        .order_by(Application.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
    ).all()

    application_ids = [app.id for app, _, _ in rows]
    history_by_application = {application_id: [] for application_id in application_ids}
    if application_ids:
        events = db.scalars(
            select(ApplicationStatusEvent)
            .where(ApplicationStatusEvent.application_id.in_(application_ids))
            .order_by(ApplicationStatusEvent.occurred_at, ApplicationStatusEvent.id)
        ).all()
        for event in events:
            history_by_application[event.application_id].append(
                ApplicationStatusEventOut(
                    from_status=event.from_status,
                    to_status=event.to_status,
                    actor_role=event.actor_role,
                    occurred_at=event.occurred_at,
                )
            )

    return ApplicantList(
        total=total,
        page=page,
        limit=limit,
        status_counts=status_counts,
        items=[
            ApplicantOut(
                application_id=app.id,
                seeker_id=seeker.id,
                name=profile.name if profile else "",
                email=seeker.email,
                headline=profile.headline if profile else "",
                skills=profile.skills if profile else "",
                status=app.status,
                applied_at=app.applied_at,
                status_history=history_by_application[app.id],
            )
            for app, seeker, profile in rows
        ],
    )
