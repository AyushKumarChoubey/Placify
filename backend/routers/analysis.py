from typing import List

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.dependencies import require_seeker
from backend.models import AnalysisHistory, User
from backend.schemas.analysis import (
    AnalysisHistoryOut,
    AnalysisRequest,
    AnalysisResult,
)
from backend.services.matcher import analyse_resume
from backend.services.resume_parser import MAX_BYTES, ParseError, extract_text
from backend.services.skill_extractor import get_vocabulary

router = APIRouter(prefix="/analysis", tags=["analysis"])


@router.post("/resume-job", response_model=AnalysisResult)
def analyse(
    payload: AnalysisRequest,
    user: User = Depends(require_seeker),
    db: Session = Depends(get_db),
):
    result = analyse_resume(
        payload.resume_text,
        payload.job_text,
        payload.required_skills,
        get_vocabulary(db),
    )

    db.add(
        AnalysisHistory(
            seeker_id=user.id,
            job_id=payload.job_id,
            score=result["score"],
            matched=result["matched"],
            missing=result["missing"],
        )
    )
    db.commit()

    return result


@router.get("/history", response_model=List[AnalysisHistoryOut])
def history(
    user: User = Depends(require_seeker), db: Session = Depends(get_db)
):
    return db.scalars(
        select(AnalysisHistory)
        .where(AnalysisHistory.seeker_id == user.id)
        .order_by(AnalysisHistory.id.desc())
        .limit(20)
    ).all()


@router.post("/parse-resume")
async def parse_resume(
    file: UploadFile = File(...),
    user: User = Depends(require_seeker),
):
    # Bound memory use even when a client bypasses Streamlit's uploader limit.
    data = await file.read(MAX_BYTES + 1)
    try:
        text = extract_text(file.filename, data)
    except ParseError as error:
        raise HTTPException(status_code=422, detail=str(error))
    return {"text": text, "characters": len(text)}
