from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.dependencies import get_current_user, require_seeker
from backend.models import Application, Job, User
from backend.schemas.application import (
    ApplicationOut,
    ApplicationStatusUpdate,
)

router = APIRouter(tags=["applications"])


def to_out(app: Application, job: Job) -> ApplicationOut:
    return ApplicationOut(
        id=app.id,
        job_id=job.id,
        title=job.title,
        company=job.company,
        status=app.status,
        applied_at=app.applied_at,
    )


@router.post(
    "/jobs/{job_id}/apply", response_model=ApplicationOut, status_code=201
)
def apply_to_job(
    job_id: int,
    user: User = Depends(require_seeker),
    db: Session = Depends(get_db),
):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")

    already = db.scalar(
        select(Application).where(
            Application.seeker_id == user.id, Application.job_id == job_id
        )
    )
    if already:
        raise HTTPException(
            status_code=409, detail="You have already applied to this job."
        )

    application = Application(seeker_id=user.id, job_id=job_id)
    db.add(application)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="You have already applied to this job."
        )

    db.refresh(application)
    return to_out(application, job)


@router.get("/applications/me", response_model=List[ApplicationOut])
def my_applications(
    user: User = Depends(require_seeker), db: Session = Depends(get_db)
):
    rows = db.execute(
        select(Application, Job)
        .join(Job, Job.id == Application.job_id)
        .where(Application.seeker_id == user.id)
        .order_by(Application.id.desc())
    ).all()
    return [to_out(app, job) for app, job in rows]


@router.patch("/applications/{application_id}", response_model=ApplicationOut)
def update_status(
    application_id: int,
    payload: ApplicationStatusUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    application = db.get(Application, application_id)
    if application is None:
        raise HTTPException(status_code=404, detail="Application not found.")

    job = db.get(Job, application.job_id)

    if user.role == "seeker":
        if application.seeker_id != user.id:
            raise HTTPException(status_code=403, detail="Not your application.")
        if payload.status != "Withdrawn":
            raise HTTPException(
                status_code=403,
                detail="Seekers can only set the status to 'Withdrawn'.",
            )
    else:
        if job.recruiter_id != user.id:
            raise HTTPException(
                status_code=403,
                detail="This application is not for one of your listings.",
            )

    application.status = payload.status
    db.commit()
    db.refresh(application)
    return to_out(application, job)