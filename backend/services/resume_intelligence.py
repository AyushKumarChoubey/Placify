"""Deterministic, evidence-only resume and job requirement extraction.

This module does not generate or infer candidate qualifications. A skill is
reported only when an explicit vocabulary term or known alias occurs in the
source text. Experience is considered only when a number of years is stated
near an experience reference. Education evidence is read from an explicitly
labelled education section. TF-IDF is lexical similarity, not semantic AI.
"""

import re
from collections import Counter
from math import log, sqrt
from typing import Iterable

from sklearn.feature_extraction.text import TfidfVectorizer

from backend.services.skill_extractor import DEFAULT_SKILLS, skill_in_text


# Build sklearn's configured analyzer once. The matching path compares one
# resume with one job, so refitting a vectorizer for every pair is avoidable.
# This analyzer keeps sklearn's tokenization and English stop-word behavior.
_TFIDF_ANALYZER = TfidfVectorizer(stop_words="english").build_analyzer()


SKILL_ALIASES = {
    "javascript": ("javascript", "js", "ecmascript"),
    "typescript": ("typescript", "ts"),
    "react": ("react", "react.js", "reactjs"),
    "node.js": ("node.js", "nodejs", "node js"),
    "postgresql": ("postgresql", "postgres", "postgre sql"),
    "scikit-learn": ("scikit-learn", "scikit learn", "sklearn"),
    "machine learning": ("machine learning", "ml"),
    "amazon web services": ("amazon web services", "aws"),
    "google cloud platform": ("google cloud platform", "gcp"),
    "kubernetes": ("kubernetes", "k8s"),
    "c++": ("c++", "cpp"),
    "c programming": ("c programming", "language c"),
    "rest api": ("rest api", "restful api", "rest apis"),
}
_ALIAS_TO_CANONICAL = {
    alias.casefold(): canonical
    for canonical, aliases in SKILL_ALIASES.items()
    for alias in aliases
}

_SECTION_HEADINGS = {
    "experience": {
        "experience", "work experience", "professional experience",
        "work history", "employment history", "career history",
    },
    "education": {"education", "academic background", "academic history"},
    "certifications": {"certifications", "certificates", "licenses", "licences"},
    "projects": {"projects", "selected projects", "project experience"},
    "achievements": {"achievements", "accomplishments", "awards", "honors", "honours"},
}
_HEADING_LOOKUP = {
    heading: section
    for section, headings in _SECTION_HEADINGS.items()
    for heading in headings
}
_PREFERRED_CUE = re.compile(
    r"\b(preferred|preferably|nice[- ]to[- ]have|bonus|desirable|optional|"
    r"good[- ]to[- ]have|would be a plus)\b",
    re.IGNORECASE,
)
_REQUIRED_CUE = re.compile(
    r"\b(required|mandatory|must[- ]have|essential|minimum requirement)\b",
    re.IGNORECASE,
)
_YEAR_TOKEN = re.compile(r"\b(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\b", re.I)
_DEGREE_PATTERNS = {
    "doctorate": re.compile(r"\b(?:ph\.?d\.?|doctorate|doctoral degree)\b", re.I),
    "master": re.compile(
        r"\b(?:master(?:'s)?(?: degree)?|mba|m\.?sc\.?|m\.?tech\.?|m\.?eng\.?)\b", re.I
    ),
    "bachelor": re.compile(
        r"\b(?:bachelor(?:'s)?(?: degree)?|b\.?sc\.?|b\.?tech\.?|b\.?eng\.?)\b", re.I
    ),
    "associate": re.compile(r"\bassociate(?:'s)? degree\b", re.I),
    "diploma": re.compile(r"\b(?:diploma|certificate program)\b", re.I),
    "high_school": re.compile(r"\b(?:high school diploma|secondary school certificate)\b", re.I),
}
_DEGREE_RANK = {
    "high_school": 0,
    "diploma": 1,
    "associate": 1,
    "bachelor": 2,
    "master": 3,
    "doctorate": 4,
}
_SKILL_GROUPS = {
    "programming_languages": {"python", "java", "javascript", "typescript", "c++", "c programming"},
    "frameworks": {"react", "node.js", "django", "flask", "fastapi", "express.js", "bootstrap", "streamlit"},
    "tools_and_technologies": {
        "sql", "mysql", "postgresql", "mongodb", "docker", "aws",
        "amazon web services", "google cloud platform", "gcp", "kubernetes",
        "git", "scikit-learn", "pandas", "numpy", "power bi", "figma",
    },
}


def canonical_skill(value: str) -> str:
    cleaned = re.sub(r"\s+", " ", (value or "").strip().casefold())
    return _ALIAS_TO_CANONICAL.get(cleaned, cleaned)


def _variants(skill: str) -> tuple[str, ...]:
    canonical = canonical_skill(skill)
    return SKILL_ALIASES.get(canonical, (canonical,))


def _clean_line(line: str) -> str:
    return re.sub(r"^\s*(?:[-*•▪]+|\d+[.)])\s*", "", line).strip()


def _section_lines(text: str) -> dict[str, list[str]]:
    result = {section: [] for section in _SECTION_HEADINGS}
    active = None
    for raw_line in (text or "").splitlines():
        line = _clean_line(raw_line)
        if not line:
            continue
        heading = re.sub(r"[:\s]+$", "", line.casefold()).strip()
        section = _HEADING_LOOKUP.get(heading)
        if section:
            active = section
            continue
        if heading in {
            "summary", "profile", "objective", "skills", "technical skills",
            "responsibilities", "references", "languages", "contact",
            "personal details",
        }:
            active = None
            continue
        if active and len(result[active]) < 25:
            result[active].append(line[:400])
    return result


def extract_normalized_skills(
    text: str, vocabulary: Iterable[str] | None = None
) -> set[str]:
    known = {canonical_skill(item) for item in (vocabulary or DEFAULT_SKILLS) if item}
    return {
        skill
        for skill in known
        if any(skill_in_text(alias, text or "") for alias in _variants(skill))
    }


def _explicit_experience_years(text: str, *, field_is_experience: bool = False):
    values = []
    source = text or ""
    for match in _YEAR_TOKEN.finditer(source):
        context = source[max(0, match.start() - 55): match.end() + 55].casefold()
        if field_is_experience or "experience" in context or "professional" in context:
            values.append(float(match.group(1)))
    return max(values) if values else None


def _degree_levels(text: str) -> list[str]:
    found = [level for level, pattern in _DEGREE_PATTERNS.items() if pattern.search(text or "")]
    return sorted(found, key=lambda level: _DEGREE_RANK[level], reverse=True)


def extract_job_profile(
    description: str,
    *,
    job_skills: str = "",
    job_experience: str = "",
    job_education: str = "",
    vocabulary: Iterable[str] | None = None,
) -> dict:
    """Extract job requirements and responsibility text explicitly supplied."""
    vocabulary = list(vocabulary or DEFAULT_SKILLS)
    required, preferred = _description_skill_requirements(description, vocabulary)
    required |= _listed_skills(job_skills)
    preferred -= required
    technologies = (
        required
        | preferred
        | extract_normalized_skills(description, vocabulary)
        | _listed_skills(job_skills)
    )

    responsibility_headings = {
        "responsibilities", "key responsibilities", "what you will do",
        "what you'll do", "what you’ll do", "job duties", "role duties",
    }
    stop_headings = {
        "requirements", "qualifications", "about you", "preferred qualifications",
        "required qualifications", "benefits", "what we offer", "skills",
        "required", "required skills", "preferred", "preferred skills",
    }
    responsibilities = []
    collecting = False
    for raw_line in (description or "").splitlines():
        line = _clean_line(raw_line)
        heading = re.sub(r"[:\s]+$", "", line.casefold()).strip()
        if re.match(
            r"^(?:required|preferred|requirements|qualifications|benefits|education|experience)\s*:",
            line,
            re.I,
        ):
            collecting = False
            continue
        if heading in responsibility_headings:
            collecting = True
            continue
        if heading in stop_headings:
            collecting = False
            continue
        if collecting and line and len(responsibilities) < 20:
            responsibilities.append(line[:400])

    return {
        "required_skills": sorted(required),
        "preferred_skills": sorted(preferred),
        "technologies": sorted(technologies),
        "required_experience_years": _job_experience_years(
            job_experience, description
        ),
        "required_education_level": _job_education(description, job_education)[0],
        "education_requirement_type": _job_education(description, job_education)[1],
        "responsibilities": responsibilities,
    }


def _group_skills(skills: Iterable[str]) -> dict[str, list[str]]:
    groups = {name: [] for name in _SKILL_GROUPS}
    groups["other_explicit_skills"] = []
    for skill in sorted(set(skills)):
        group = next(
            (name for name, values in _SKILL_GROUPS.items() if skill in values),
            "other_explicit_skills",
        )
        groups[group].append(skill)
    return groups


def extract_resume_profile(
    text: str, vocabulary: Iterable[str] | None = None
) -> dict:
    """Extract explicit skills and labelled sections; never generate content."""
    source = text or ""
    sections = _section_lines(source)
    skills = sorted(extract_normalized_skills(source, vocabulary))
    education_text = "\n".join(sections["education"])
    return {
        "skills": skills,
        "skill_groups": _group_skills(skills),
        "experience_years": _explicit_experience_years(
            "\n".join(sections["experience"]), field_is_experience=True
        ),
        "experience": sections["experience"],
        "education_levels": _degree_levels(education_text),
        "education": sections["education"],
        "certifications": sections["certifications"],
        "projects": sections["projects"],
        "achievements": sections["achievements"],
    }


def _skills_in_line(line: str, vocabulary: Iterable[str]) -> set[str]:
    known = {canonical_skill(item) for item in vocabulary if item}
    return {
        skill for skill in known
        if any(skill_in_text(alias, line) for alias in _variants(skill))
    }


def _description_skill_requirements(
    description: str, vocabulary: Iterable[str]
) -> tuple[set[str], set[str]]:
    required: set[str] = set()
    preferred: set[str] = set()
    section_mode = None
    for line in (description or "").splitlines():
        cleaned = _clean_line(line)
        lowered = cleaned.casefold()
        if not cleaned:
            continue

        line_mode = (
            "preferred" if _PREFERRED_CUE.search(lowered)
            else "required" if _REQUIRED_CUE.search(lowered)
            else None
        )
        if re.search(r"\b(preferred|nice[- ]to[- ]have|bonus|desirable)\b", lowered):
            section_mode = "preferred"
        elif re.search(r"\b(required|must[- ]have|mandatory)\b", lowered):
            section_mode = "required"
        elif re.fullmatch(
            r"(?:responsibilities|what you(?:'|’)ll do|about the role|"
            r"qualifications|requirements|about you|skills)\s*: ?", lowered.strip()
        ):
            section_mode = None

        for skill in _skills_in_line(cleaned, vocabulary):
            variants = _variants(skill)
            positions = [
                match.start()
                for variant in variants
                for match in re.finditer(
                    r"(?<!\w)" + re.escape(variant) + r"(?!\w)", cleaned, re.I
                )
            ]
            position = min(positions, default=0)
            left = max(0, position - 90)
            right = min(len(lowered), position + max(map(len, variants), default=0) + 90)
            context = lowered[left:right]
            preferred_positions = [m.start() + left for m in _PREFERRED_CUE.finditer(context)]
            required_positions = [m.start() + left for m in _REQUIRED_CUE.finditer(context)]
            pref_distance = min((abs(pos - position) for pos in preferred_positions), default=10**6)
            req_distance = min((abs(pos - position) for pos in required_positions), default=10**6)
            if pref_distance < req_distance and pref_distance <= 90:
                preferred.add(skill)
            elif req_distance <= 90:
                required.add(skill)
            elif line_mode:
                (preferred if line_mode == "preferred" else required).add(skill)
            elif section_mode:
                (preferred if section_mode == "preferred" else required).add(skill)
    required -= preferred
    return required, preferred


def _listed_skills(value: str) -> set[str]:
    return {
        canonical_skill(part.strip().strip("•-* "))
        for part in re.split(r"[,;\n|]+", value or "")
        if part.strip().strip("•-* ")
    }


def _job_experience_years(experience: str, description: str):
    explicit = _explicit_experience_years(experience, field_is_experience=True)
    if explicit is not None:
        return explicit
    for line in (description or "").splitlines():
        lowered = line.casefold()
        if _YEAR_TOKEN.search(line) and (
            "experience" in lowered or _REQUIRED_CUE.search(lowered)
            or re.search(r"\b(?:at least|minimum of)\b", lowered)
        ):
            value = _explicit_experience_years(line, field_is_experience=True)
            if value is not None:
                return value
    return None


def _job_education(description: str, education_field: str):
    field_levels = _degree_levels(education_field)
    if field_levels:
        if _PREFERRED_CUE.search(education_field) and not _REQUIRED_CUE.search(education_field):
            return field_levels[0], "preferred"
        return field_levels[0], "required"
    for line in (description or "").splitlines():
        levels = _degree_levels(line)
        if not levels:
            continue
        if _PREFERRED_CUE.search(line) and not _REQUIRED_CUE.search(line):
            return levels[0], "preferred"
        if _REQUIRED_CUE.search(line):
            return levels[0], "required"
    return None, None


def lexical_text_similarity(resume_text: str, job_text: str) -> int:
    """Return TF-IDF cosine similarity; this is lexical, not semantic."""
    if not (resume_text or "").strip() or not (job_text or "").strip():
        return 0
    try:
        resume_terms = Counter(_TFIDF_ANALYZER(resume_text))
        job_terms = Counter(_TFIDF_ANALYZER(job_text))
        if not resume_terms or not job_terms:
            return 0

        numerator = resume_norm = job_norm = 0.0
        for term in resume_terms.keys() | job_terms.keys():
            resume_tf = resume_terms.get(term, 0)
            job_tf = job_terms.get(term, 0)
            document_frequency = int(resume_tf > 0) + int(job_tf > 0)
            # Match sklearn's smooth_idf=True default for a two-document fit:
            # log((1 + n_documents) / (1 + document_frequency)) + 1.
            idf = log(3 / (1 + document_frequency)) + 1.0
            resume_weight = resume_tf * idf
            job_weight = job_tf * idf
            numerator += resume_weight * job_weight
            resume_norm += resume_weight * resume_weight
            job_norm += job_weight * job_weight

        if not numerator:
            return 0
        return round(100 * numerator / sqrt(resume_norm * job_norm))
    except (ValueError, TypeError):
        return 0


def build_resume_job_match(
    resume_text: str,
    job_description: str,
    *,
    job_skills: str = "",
    job_experience: str = "",
    job_education: str = "",
    vocabulary: Iterable[str] | None = None,
) -> dict:
    """Return transparent coverage measures and source-grounded explanations.

    Required and preferred skill coverage are reported separately rather than
    collapsed into an unvalidated composite score. Missing candidate facts are
    marked unknown and excluded from coverage. Lexical similarity is a
    separate tie-break signal only.
    """
    vocabulary = list(vocabulary or DEFAULT_SKILLS)
    job_profile = extract_job_profile(
        job_description,
        job_skills=job_skills,
        job_experience=job_experience,
        job_education=job_education,
        vocabulary=vocabulary,
    )
    required = set(job_profile["required_skills"])
    preferred = set(job_profile["preferred_skills"])

    profile = extract_resume_profile(resume_text, vocabulary)
    candidate_skills = set(profile["skills"])
    # Recruiter-entered requirements may be newer than the platform's skill
    # vocabulary. Compare every stated requirement directly against the text.
    matched_required = {
        skill for skill in required
        if skill in candidate_skills
        or any(skill_in_text(alias, resume_text or "") for alias in _variants(skill))
    }
    matched_preferred = {
        skill for skill in preferred
        if skill in candidate_skills
        or any(skill_in_text(alias, resume_text or "") for alias in _variants(skill))
    }
    missing_required = sorted(required - matched_required)
    missing_preferred = sorted(preferred - matched_preferred)

    explicit_skills = sorted(set(profile["skills"]) | matched_required | matched_preferred)
    profile["skills"] = explicit_skills
    profile["skill_groups"] = _group_skills(explicit_skills)
    candidate_years = profile["experience_years"]
    required_years = _job_experience_years(job_experience, job_description)
    experience_status = "not_required"
    if required_years is not None:
        experience_status = (
            "not_stated" if candidate_years is None
            else "meets" if candidate_years >= required_years
            else "below"
        )

    required_degree, education_kind = _job_education(job_description, job_education)
    candidate_degrees = profile["education_levels"]
    candidate_degree = candidate_degrees[0] if candidate_degrees else None
    education_status = "not_required"
    if required_degree:
        education_status = (
            "not_stated" if candidate_degree is None
            else "level_stated" if _DEGREE_RANK[candidate_degree] >= _DEGREE_RANK[required_degree]
            else "below_level_stated"
        )

    explanations = []
    if matched_required:
        explanations.append("Required skills explicitly mentioned: " + ", ".join(sorted(matched_required)))
    if missing_required:
        explanations.append("Required skills not found in the resume text: " + ", ".join(missing_required))
    if matched_preferred:
        explanations.append("Preferred skills explicitly mentioned: " + ", ".join(sorted(matched_preferred)))
    if missing_preferred:
        explanations.append("Preferred skills not found in the resume text: " + ", ".join(missing_preferred))
    if required_years is not None:
        explanations.append(
            "Experience requirement: " + f"{required_years:g} years; "
            + ("the resume does not state years of experience." if candidate_years is None
               else f"the resume states {candidate_years:g} years of experience.")
        )
    if required_degree:
        explanations.append(
            f"Education requirement: {required_degree}; "
            + ("no degree level is stated in the labelled education section."
               if candidate_degree is None else
               f"the labelled education section mentions {candidate_degree}; "
               "credential completion is not verified.")
        )
    if not explanations:
        explanations.append("No explicit structured requirements were identified.")

    return {
        "required_skill_coverage": round(100 * len(matched_required) / len(required)) if required else None,
        "preferred_skill_coverage": round(100 * len(matched_preferred) / len(preferred)) if preferred else None,
        "required_skills": sorted(required),
        "preferred_skills": sorted(preferred),
        "matched_required_skills": sorted(matched_required),
        "missing_required_skills": missing_required,
        "matched_preferred_skills": sorted(matched_preferred),
        "missing_preferred_skills": missing_preferred,
        "candidate_experience_years": candidate_years,
        "required_experience_years": required_years,
        "experience_status": experience_status,
        "candidate_education_level": candidate_degree,
        "required_education_level": required_degree,
        "education_status": education_status,
        "education_requirement_type": education_kind,
        "lexical_similarity": lexical_text_similarity(resume_text, job_description),
        "explanations": explanations,
        "resume_profile": profile,
        "job_profile": job_profile,
    }


def match_sort_key(result: dict) -> tuple:
    """Lexicographic order: required coverage, preference coverage, lexical text.

    Missing experience or education evidence is not converted to a negative
    score and is not a ranking signal.
    """
    required = result.get("required_skill_coverage")
    preferred = result.get("preferred_skill_coverage")
    return (
        -(required if required is not None else -1),
        -(preferred if preferred is not None else -1),
        -result.get("lexical_similarity", 0),
    )
