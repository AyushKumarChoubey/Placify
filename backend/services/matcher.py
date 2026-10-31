from typing import Iterable, Optional

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from backend.services.skill_extractor import extract_skills, skill_in_text


def text_similarity(resume_text: str, job_text: str) -> int:
    """TF-IDF cosine similarity between two texts, as a 0-100 integer."""
    try:
        vectors = TfidfVectorizer(stop_words="english").fit_transform(
            [resume_text, job_text]
        )
        score = cosine_similarity(vectors[0], vectors[1])[0][0]
        return round(float(score) * 100)
    except ValueError:
        # Raised when the texts contain no usable words
        return 0


def analyse_resume(
    resume_text: str,
    job_text: str,
    required_input: Optional[str] = None,
    vocabulary: Optional[Iterable[str]] = None,
) -> dict:
    resume_skills = extract_skills(resume_text, vocabulary)

    if required_input and required_input.strip():
        required = {
            s.strip().lower() for s in required_input.split(",") if s.strip()
        }
        # Check typed skills directly against the resume text, so skills
        # outside the known list are still matched correctly.
        matched = {s for s in required if skill_in_text(s, resume_text)}
    else:
        required = extract_skills(job_text, vocabulary)
        matched = resume_skills & required

    missing = required - matched
    score = round(100 * len(matched) / len(required)) if required else 0

    return {
        "score": score,
        "similarity": text_similarity(resume_text, job_text),
        "matched": sorted(matched),
        "missing": sorted(missing),
        "resume_skills": sorted(resume_skills),
        "job_skills": sorted(required),
    }