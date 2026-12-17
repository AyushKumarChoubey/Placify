"""Fail-closed audit writes for recruiter access to opted-in resumes."""

from fastapi import HTTPException
from sqlalchemy import insert
from sqlalchemy.orm import Session

from backend.models import Resume, ResumeAccessEvent


def record_resume_access(
    db: Session, recruiter_id: int, resumes: list[Resume], action: str
) -> None:
    """Persist metadata-only access records before any protected data returns."""
    if not resumes:
        return
    try:
        # Use one executemany operation for a page of results. Audit records
        # remain mandatory and commit before the protected response is built.
        db.execute(
            insert(ResumeAccessEvent),
            [
                {
                    "recruiter_id": recruiter_id,
                    "resume_id": resume.id,
                    "action": action,
                }
                for resume in resumes
            ],
        )
        db.commit()
    except Exception as error:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail="Resume access could not be audited; access was denied.",
        ) from error
