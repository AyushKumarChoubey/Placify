import re
from typing import Iterable, Optional, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import Skill

DEFAULT_SKILLS = [
    "python", "java", "c++", "c programming", "sql", "mysql",
    "html", "css", "javascript", "react",
    "machine learning", "data analysis", "flask",
    "django", "git", "excel", "communication",
    "problem solving", "pandas", "numpy", "rest api",
    "node.js", "mongodb", "docker", "aws",
    "typescript", "bootstrap", "streamlit",
    "scikit-learn", "power bi", "figma",
    "data structures", "oop", "express.js",
    "data structures and algorithms", "api",
    "software engineering", "computer networks",
    "operating systems", "fastapi", "postgresql",
]


def get_vocabulary(db: Session) -> list:
    """Skills from the database, or the defaults if the table is empty."""
    names = list(db.scalars(select(Skill.name)))
    return names or DEFAULT_SKILLS


def skill_in_text(skill: str, text: str) -> bool:
    """Whole-word match, so 'java' does not match inside 'javascript'."""
    pattern = r"(?<!\w)" + re.escape(skill.lower()) + r"(?!\w)"
    return re.search(pattern, (text or "").lower()) is not None


def extract_skills(
    text: str, vocabulary: Optional[Iterable[str]] = None
) -> Set[str]:
    vocabulary = vocabulary or DEFAULT_SKILLS
    return {skill for skill in vocabulary if skill_in_text(skill, text)}