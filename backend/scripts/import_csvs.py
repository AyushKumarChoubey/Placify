"""Import CSV datasets. Run from project root: python -m backend.scripts.import_csvs"""
from pathlib import Path
from typing import Optional

import pandas as pd
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

import backend.models  # noqa: F401
from backend.database import Base, SessionLocal, engine
from backend.models import Job, Resume, Skill
from backend.services.skill_extractor import DEFAULT_SKILLS

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "raw"
BATCH = 1000


def read_csv(name: str) -> Optional[pd.DataFrame]:
    path = DATA_DIR / name
    if not path.exists():
        print(f"Skipping {name}: file not found in data/raw")
        return None
    return pd.read_csv(path, dtype=str, encoding="utf-8", encoding_errors="replace")


def col(df, *names):
    cols = {str(c).lower(): c for c in df.columns}
    for n in names:
        if n.lower() in cols:
            return cols[n.lower()]
    return None


def clean(v, limit=None):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    t = str(v).replace("\x00", "").strip()
    if t.lower() == "nan":
        return ""
    return t[:limit] if limit else t


def flush(db: Session, model, batch: list):
    if batch:
        db.execute(insert(model), batch)
        db.commit()
        batch.clear()


def import_jobs(db: Session):
    df = read_csv("naukri_com-job_sample.csv")
    if df is None:
        return
    c = {k: col(df, *v) for k, v in {
        "title": ("jobtitle", "title"), "company": ("company",),
        "location": ("joblocation_address", "location"), "skills": ("skills",),
        "desc": ("jobdescription", "description"), "id": ("uniq_id", "jobid", "id"),
        "exp": ("experience",), "edu": ("education",), "ind": ("industry",),
        "pay": ("payrate",)}.items()}
    get = lambda row, k, lim=None: clean(row[c[k]], lim) if c[k] else ""
    seen = set(db.scalars(select(Job.external_id).where(Job.external_id.is_not(None))))
    batch, added = [], 0
    for i, row in df.iterrows():
        eid = get(row, "id", 100) or f"row-{i}"
        if eid in seen:
            continue
        seen.add(eid)
        batch.append({"recruiter_id": None, "source": "naukri_csv", "external_id": eid,
            "title": get(row, "title", 500) or "Untitled role", "company": get(row, "company", 500),
            "location": get(row, "location"), "job_type": None, "skills": get(row, "skills"),
            "description": get(row, "desc"), "experience": get(row, "exp") or None,
            "education": get(row, "edu") or None, "industry": get(row, "ind") or None,
            "pay": get(row, "pay") or None})
        added += 1
        if len(batch) >= BATCH:
            flush(db, Job, batch)
    flush(db, Job, batch)
    print(f"Jobs imported: {added}")


def import_resumes(db: Session):
    if db.scalar(select(Resume.id).where(Resume.source == "dataset").limit(1)):
        print("Resumes already imported, skipping.")
        return
    df = read_csv("Resume.csv")
    if df is None:
        return
    ct, cc, ci = col(df, "Resume_str", "resume_text"), col(df, "Category"), col(df, "ID")
    if not ct:
        raise ValueError("Resume.csv needs a Resume_str column")
    batch, added = [], 0
    for _, row in df.iterrows():
        text = clean(row[ct])
        if not text:
            continue
        batch.append({"user_id": None, "external_id": clean(row[ci], 100) if ci else None,
            "category": clean(row[cc], 100) if cc else "", "text": text,
            "source": "dataset", "consent_to_search": True})
        added += 1
        if len(batch) >= BATCH:
            flush(db, Resume, batch)
    flush(db, Resume, batch)
    print(f"Resumes imported: {added}")


def seed_skills(db: Session):
    have = set(db.scalars(select(Skill.name)))
    new = [{"name": s} for s in DEFAULT_SKILLS if s not in have]
    if new:
        db.execute(insert(Skill), new)
        db.commit()
    print(f"Skills added: {len(new)}")


if __name__ == "__main__":
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        import_jobs(db)
        import_resumes(db)
        seed_skills(db)
    print("Done.")