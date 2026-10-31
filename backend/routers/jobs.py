from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.dependencies import require_recruiter
from backend.models import Application, Job, SeekerProfile, User
from backend.schemas.application import ApplicantOut
from backend.schemas.job import JobCreate, JobList, JobOut

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("", response_model=JobList)
def search_jobs(
    q: str = "",
    location: str = "",
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
):
    query = select(Job)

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


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: int, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None:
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
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


@router.delete("/{job_id}", status_code=204)
def delete_job(
    job_id: int,
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.recruiter_id != user.id:
        raise HTTPException(
            status_code=403, detail="You can only delete your own listings."
        )

    # Remove its applications first (SQLite does not cascade by default)
    db.execute(delete(Application).where(Application.job_id == job_id))
    db.delete(job)
    db.commit()


@router.get("/{job_id}/applicants", response_model=List[ApplicantOut])
def job_applicants(
    job_id: int,
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.recruiter_id != user.id:
        raise HTTPException(
            status_code=403,
            detail="You can only view applicants for your own listings.",
        )

    rows = db.execute(
        select(Application, User, SeekerProfile)
        .join(User, User.id == Application.seeker_id)
        .outerjoin(SeekerProfile, SeekerProfile.user_id == User.id)
        .where(Application.job_id == job_id)
        .order_by(Application.id.desc())
    ).all()

    return [
        ApplicantOut(
            application_id=app.id,
            seeker_id=seeker.id,
            name=profile.name if profile else "",
            email=seeker.email,
            headline=profile.headline if profile else "",
            skills=profile.skills if profile else "",
            status=app.status,
            applied_at=app.applied_at,
        )
        for app, seeker, profile in rows
    ]