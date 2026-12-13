from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.dependencies import require_recruiter
from backend.models import Application, Job, Resume, User
from backend.services.resume_consent import current_search_consent_clause

router = APIRouter(prefix="/recruiter", tags=["recruiter"])


@router.get("/stats")
def stats(
    user: User = Depends(require_recruiter), db: Session = Depends(get_db)
):
    listings = db.scalar(
        select(func.count()).select_from(Job).where(Job.recruiter_id == user.id)
    )

    applications = db.scalar(
        select(func.count())
        .select_from(Application)
        .join(Job, Job.id == Application.job_id)
        .where(Job.recruiter_id == user.id)
    )

    searchable_resumes = db.scalar(
        select(func.count())
        .select_from(Resume)
        .where(current_search_consent_clause())
    )

    return {
        "listings": listings or 0,
        "applications": applications or 0,
        "searchable_resumes": searchable_resumes or 0,
    }
