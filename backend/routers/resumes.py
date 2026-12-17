from typing import List

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.dependencies import require_seeker
from backend.models import Resume, ResumeConsentEvent, User
from backend.schemas.resume import (
    ResumeConsentEventOut,
    ResumeConsentGrant,
    ResumeConsentPolicy,
    ResumeConsentState,
    ResumeCreate,
    ResumeDetail,
    ResumeSummary,
)
from backend.services import resume_consent
from backend.services.resume_consent import (
    ResumeNotAvailable,
    current_policy_granted_resume_ids,
    deactivate_owned_resume,
    transition_search_consent,
)
from backend.services.resume_encryption import (
    encrypt_resume_text,
    decrypt_resume_text,
    EncryptedData,
    EncryptionError,
)


router = APIRouter(prefix="/resumes", tags=["resumes"])


def _resume_summary(resume: Resume, current_policy_granted: bool) -> ResumeSummary:
    return ResumeSummary(
        id=resume.id,
        category=resume.category,
        search_enabled=bool(resume.search_enabled and current_policy_granted),
        created_at=resume.created_at,
    )


def _resume_not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Resume not found.")


def _get_decrypted_text(resume: Resume) -> str:
    """Get decrypted resume text, falling back to legacy plaintext field."""
    if resume.ciphertext and resume.wrapped_dek:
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
    # Fallback to legacy plaintext (for migration period)
    return resume.text


@router.get("/consent-policy", response_model=ResumeConsentPolicy)
def consent_policy(user: User = Depends(require_seeker)):
    return ResumeConsentPolicy(
        purpose=resume_consent.CURRENT_RESUME_SEARCH_PURPOSE,
        policy_version=resume_consent.CURRENT_RESUME_SEARCH_POLICY_VERSION,
        notice=resume_consent.RESUME_SEARCH_CONSENT_NOTICE,
    )


@router.post("", response_model=ResumeDetail, status_code=status.HTTP_201_CREATED)
def create_resume(
    payload: ResumeCreate,
    user: User = Depends(require_seeker),
    db: Session = Depends(get_db),
):
    # Encrypt the resume text
    resume = Resume(
        user_id=user.id,
        category=payload.category.strip(),
        text=payload.text,  # Legacy field for migration compatibility
        search_enabled=False,
    )
    try:
        db.add(resume)
        db.flush()  # Get the ID before encrypting

        # Encrypt and store encrypted data
        encrypted = encrypt_resume_text(payload.text, resume.id)
        resume.ciphertext = encrypted.ciphertext
        resume.wrapped_dek = encrypted.wrapped_dek
        resume.dek_nonce = encrypted.dek_nonce
        resume.kek_nonce = encrypted.kek_nonce
        resume.kek_id = encrypted.kek_id
        resume.version = encrypted.version

        db.commit()
        db.refresh(resume)
    except EncryptionError as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Encryption failed: {e}")
    except Exception:
        db.rollback()
        raise

    return ResumeDetail(
        id=resume.id,
        category=resume.category,
        search_enabled=False,
        created_at=resume.created_at,
        text=payload.text,  # Return original plaintext for immediate use
    )


@router.get("", response_model=List[ResumeSummary])
def list_resumes(
    user: User = Depends(require_seeker), db: Session = Depends(get_db)
):
    resumes = db.scalars(
        select(Resume)
        .where(Resume.user_id == user.id, Resume.deleted_at.is_(None))
        .order_by(Resume.id.desc())
    ).all()
    current_grants = current_policy_granted_resume_ids(
        db, user.id, [resume.id for resume in resumes]
    )
    return [
        _resume_summary(resume, resume.id in current_grants) for resume in resumes
    ]


@router.get("/{resume_id}", response_model=ResumeDetail)
def get_resume(
    resume_id: int,
    user: User = Depends(require_seeker),
    db: Session = Depends(get_db),
):
    resume = db.scalar(
        select(Resume).where(
            Resume.id == resume_id,
            Resume.user_id == user.id,
            Resume.deleted_at.is_(None),
        )
    )
    if resume is None:
        raise _resume_not_found()

    currently_granted = db.scalar(
        select(resume_consent.current_search_consent_clause()).where(
            Resume.id == resume.id,
            Resume.user_id == user.id,
        )
    )
    return ResumeDetail(
        id=resume.id,
        category=resume.category,
        search_enabled=bool(currently_granted),
        created_at=resume.created_at,
        text=_get_decrypted_text(resume),
    )


@router.post(
    "/{resume_id}/consent/grant", response_model=ResumeConsentState
)
def grant_resume_search_consent(
    resume_id: int,
    payload: ResumeConsentGrant,
    user: User = Depends(require_seeker),
    db: Session = Depends(get_db),
):
    if payload.policy_version != resume_consent.CURRENT_RESUME_SEARCH_POLICY_VERSION:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Consent policy changed. Review the current policy before granting consent.",
                "current_policy_version": resume_consent.CURRENT_RESUME_SEARCH_POLICY_VERSION,
                "policy_endpoint": "/resumes/consent-policy",
            },
        )

    try:
        changed = transition_search_consent(
            db,
            resume_id=resume_id,
            candidate_id=user.id,
            grant=True,
        )
    except ResumeNotAvailable:
        raise _resume_not_found()

    return ResumeConsentState(
        resume_id=resume_id,
        search_enabled=True,
        changed=changed,
        policy_version=resume_consent.CURRENT_RESUME_SEARCH_POLICY_VERSION,
        notice=resume_consent.RESUME_SEARCH_CONSENT_NOTICE,
    )


@router.post(
    "/{resume_id}/consent/revoke", response_model=ResumeConsentState
)
def revoke_resume_search_consent(
    resume_id: int,
    user: User = Depends(require_seeker),
    db: Session = Depends(get_db),
):
    try:
        changed = transition_search_consent(
            db,
            resume_id=resume_id,
            candidate_id=user.id,
            grant=False,
        )
    except ResumeNotAvailable:
        raise _resume_not_found()

    return ResumeConsentState(
        resume_id=resume_id,
        search_enabled=False,
        changed=changed,
        policy_version=resume_consent.CURRENT_RESUME_SEARCH_POLICY_VERSION,
        notice=resume_consent.RESUME_SEARCH_CONSENT_NOTICE,
    )


@router.get(
    "/{resume_id}/consent-events", response_model=List[ResumeConsentEventOut]
)
def list_resume_consent_events(
    resume_id: int,
    user: User = Depends(require_seeker),
    db: Session = Depends(get_db),
):
    owned_resume = db.scalar(
        select(Resume.id).where(
            Resume.id == resume_id,
            Resume.user_id == user.id,
        )
    )
    if owned_resume is None:
        raise _resume_not_found()

    return db.scalars(
        select(ResumeConsentEvent)
        .where(
            ResumeConsentEvent.resume_id == resume_id,
            ResumeConsentEvent.candidate_id == user.id,
        )
        .order_by(ResumeConsentEvent.id.asc())
    ).all()


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
def deactivate_resume(
    resume_id: int,
    user: User = Depends(require_seeker),
    db: Session = Depends(get_db),
):
    try:
        deactivate_owned_resume(db, resume_id=resume_id, candidate_id=user.id)
    except ResumeNotAvailable:
        raise _resume_not_found()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
