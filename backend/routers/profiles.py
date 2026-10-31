from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.dependencies import require_recruiter, require_seeker
from backend.models import RecruiterProfile, SeekerProfile, User
from backend.schemas.profile import RecruiterProfileData, SeekerProfileData

router = APIRouter(prefix="/profiles", tags=["profiles"])


@router.get("/seeker", response_model=SeekerProfileData)
def get_seeker_profile(
    user: User = Depends(require_seeker), db: Session = Depends(get_db)
):
    profile = db.get(SeekerProfile, user.id)
    if profile is None:
        profile = SeekerProfile(user_id=user.id)
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


@router.put("/seeker", response_model=SeekerProfileData)
def update_seeker_profile(
    payload: SeekerProfileData,
    user: User = Depends(require_seeker),
    db: Session = Depends(get_db),
):
    profile = db.get(SeekerProfile, user.id) or SeekerProfile(user_id=user.id)
    for field, value in payload.model_dump().items():
        setattr(profile, field, value.strip())
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


@router.get("/recruiter", response_model=RecruiterProfileData)
def get_recruiter_profile(
    user: User = Depends(require_recruiter), db: Session = Depends(get_db)
):
    profile = db.get(RecruiterProfile, user.id)
    if profile is None:
        profile = RecruiterProfile(user_id=user.id)
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


@router.put("/recruiter", response_model=RecruiterProfileData)
def update_recruiter_profile(
    payload: RecruiterProfileData,
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    profile = db.get(RecruiterProfile, user.id) or RecruiterProfile(
        user_id=user.id
    )
    for field, value in payload.model_dump().items():
        setattr(profile, field, value.strip())
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile