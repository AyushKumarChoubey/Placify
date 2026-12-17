from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.dependencies import get_current_user, require_seeker
from backend.models import Application, ApplicationStatusEvent, Job, User
from backend.schemas.application import (
    ApplicationOut,
    ApplicationStatusEventOut,
    ApplicationStatusUpdate,
)

router = APIRouter(tags=["applications"])


RECRUITER_TRANSITIONS = {
    "Applied": {"Under review", "Rejected"},
    "Under review": {"Interview", "Offer", "Rejected"},
    "Interview": {"Offer", "Rejected"},
    "Offer": set(),
    "Rejected": set(),
    "Withdrawn": set(),
}
SEEKER_WITHDRAWABLE = {"Applied", "Under review", "Interview", "Offer"}


def _status_history(db: Session, application_ids: list[int]) -> dict[int, list]:
    result = {application_id: [] for application_id in application_ids}
    if not application_ids:
        return result
    events = db.scalars(
        select(ApplicationStatusEvent)
        .where(ApplicationStatusEvent.application_id.in_(application_ids))
        .order_by(ApplicationStatusEvent.occurred_at, ApplicationStatusEvent.id)
    ).all()
    for event in events:
        result[event.application_id].append(
            ApplicationStatusEventOut(
                from_status=event.from_status,
                to_status=event.to_status,
                actor_role=event.actor_role,
                occurred_at=event.occurred_at,
            )
        )
    return result


def to_out(
    app: Application, job: Job, status_history: list | None = None
) -> ApplicationOut:
    return ApplicationOut(
        id=app.id,
        job_id=job.id,
        title=job.title,
        company=job.company,
        status=app.status,
        applied_at=app.applied_at,
        status_history=status_history or [],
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
    if job.status != "Published":
        raise HTTPException(status_code=409, detail="This job is not accepting applications.")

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
        db.flush()
        event = ApplicationStatusEvent(
            application_id=application.id,
            from_status=None,
            to_status="Applied",
            actor_user_id=user.id,
            actor_role="seeker",
        )
        db.add(event)
        db.commit()
    except IntegrityError:
        db.rollback()
        existing_id = db.scalar(
            select(Application.id).where(
                Application.seeker_id == user.id,
                Application.job_id == job_id,
            )
        )
        if existing_id:
            raise HTTPException(
                status_code=409, detail="You have already applied to this job."
            )
        raise HTTPException(
            status_code=503,
            detail="The application could not be recorded. Please try again.",
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail="The application could not be recorded. Please try again.",
        )
    try:
        db.refresh(application)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=503, detail="The application could not be loaded. Please retry."
        )
    histories = _status_history(db, [application.id])
    return to_out(application, job, histories[application.id])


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
    histories = _status_history(db, [app.id for app, _ in rows])
    return [to_out(app, job, histories[app.id]) for app, job in rows]


@router.patch("/applications/{application_id}", response_model=ApplicationOut)
def update_status(
    application_id: int,
    payload: ApplicationStatusUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    application = db.scalar(
        select(Application)
        .where(Application.id == application_id)
        .with_for_update()
    )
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
        if application.status not in SEEKER_WITHDRAWABLE and application.status != "Withdrawn":
            raise HTTPException(
                status_code=409,
                detail="This application can no longer be withdrawn.",
            )
    else:
        if user.role != "recruiter":
            raise HTTPException(status_code=403, detail="Not authorized.")
        if job.recruiter_id != user.id:
            raise HTTPException(
                status_code=403,
                detail="This application is not for one of your listings.",
            )

        if payload.status != application.status and payload.status not in RECRUITER_TRANSITIONS.get(
            application.status, set()
        ):
            raise HTTPException(
                status_code=409,
                detail=f"Cannot change application status from {application.status} to {payload.status}.",
            )

    if payload.status == application.status:
        histories = _status_history(db, [application.id])
        return to_out(application, job, histories[application.id])

    old_status = application.status
    try:
        result = db.execute(
            update(Application)
            .where(Application.id == application.id, Application.status == old_status)
            .values(status=payload.status)
            .execution_options(synchronize_session=False)
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail="The application changed concurrently. Refresh and try again.",
        )
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Application status changed concurrently. Refresh and try again.",
        )
    db.add(
        ApplicationStatusEvent(
            application_id=application.id,
            from_status=old_status,
            to_status=payload.status,
            actor_user_id=user.id,
            actor_role=user.role,
        )
    )
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail="The status change could not be recorded. Please try again.",
        )
    db.expire(application)
    db.refresh(application)
    histories = _status_history(db, [application.id])
    return to_out(application, job, histories[application.id])
