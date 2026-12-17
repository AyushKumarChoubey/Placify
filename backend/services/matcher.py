"""Resume-to-job matching with compatibility fields for older clients."""

from typing import Iterable, Optional

from backend.services.resume_intelligence import (
    SKILL_ALIASES,
    build_resume_job_match,
    canonical_skill,
    extract_normalized_skills,
)
from backend.services.skill_extractor import DEFAULT_SKILLS, extract_skills, skill_in_text


def _mentioned(skill: str, text: str) -> bool:
    canonical = canonical_skill(skill)
    variants = SKILL_ALIASES.get(canonical, (canonical,))
    return any(skill_in_text(alias, text or "") for alias in variants)


def analyse_resume(
    resume_text: str,
    job_text: str,
    required_input: Optional[str] = None,
    vocabulary: Optional[Iterable[str]] = None,
) -> dict:
    """Analyse a resume and keep the established response fields stable.

    `score`, `matched`, `missing`, `resume_skills`, and `job_skills` preserve
    the legacy keyword-overlap contract. New clients can use separate
    requirement coverage, experience/education evidence, and explanations.
    """
    vocabulary = list(vocabulary or DEFAULT_SKILLS)
    resume_skills = extract_skills(resume_text, vocabulary)
    if required_input and required_input.strip():
        required = {
            canonical_skill(item.strip())
            for item in required_input.split(",") if item.strip()
        }
    else:
        required = {
            canonical_skill(skill) for skill in extract_skills(job_text, vocabulary)
        }
    matched = {skill for skill in required if _mentioned(skill, resume_text)}
    missing = required - matched
    score = round(100 * len(matched) / len(required)) if required else 0

    structured = build_resume_job_match(
        resume_text,
        job_text,
        job_skills=required_input or "",
        vocabulary=vocabulary,
    )
    return {
        "score": score,
        "similarity": structured["lexical_similarity"],
        "matched": sorted(matched),
        "missing": sorted(missing),
        "resume_skills": sorted({canonical_skill(s) for s in resume_skills}),
        "job_skills": sorted(required),
        **structured,
    }
