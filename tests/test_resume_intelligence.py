from backend.services.resume_intelligence import (
    build_resume_job_match,
    extract_job_profile,
    extract_resume_profile,
    match_sort_key,
)
from backend.services.matcher import analyse_resume


def test_known_skill_aliases_are_normalized_without_substring_matches():
    profile = extract_resume_profile(
        "JavaScript, AWS, Postgres, ReactJS, and C++ experience.",
        ["javascript", "aws", "postgresql", "react", "c++", "java"],
    )
    assert profile["skills"] == [
        "amazon web services", "c++", "javascript", "postgresql", "react"
    ]
    assert "java" not in profile["skills"]


def test_job_matching_separates_required_preferred_and_unknown_skill_mentions():
    result = build_resume_job_match(
        "Python and AWS used to deploy a web service.",
        "Required skills: Python, SQL\nPreferred skills: AWS, Docker",
        vocabulary=["python", "sql", "aws", "docker"],
    )
    assert result["required_skills"] == ["python", "sql"]
    assert result["preferred_skills"] == ["amazon web services", "docker"]
    assert result["matched_required_skills"] == ["python"]
    assert result["missing_required_skills"] == ["sql"]
    assert result["matched_preferred_skills"] == ["amazon web services"]
    assert result["missing_preferred_skills"] == ["docker"]
    assert result["required_skill_coverage"] == 50
    assert result["preferred_skill_coverage"] == 50


def test_recruiter_entered_skill_outside_vocabulary_still_matches_exactly():
    result = build_resume_job_match(
        "Rust services in production.", "Build backend systems.", job_skills="Rust"
    )
    assert result["matched_required_skills"] == ["rust"]
    assert result["required_skill_coverage"] == 100


def test_experience_and_education_use_explicit_resume_sections_only():
    profile = extract_resume_profile(
        "Summary\nBachelor's degree.\n2020-2025\n"
        "Experience\n- 4 years of professional experience\n"
        "Education\n- Master of Science in Computing"
    )
    assert profile["experience_years"] == 4
    # A degree mention outside the labelled education section is not treated
    # as qualification evidence.
    assert profile["education_levels"] == ["master"]

    no_section = extract_resume_profile(
        "Bachelor's degree. Worked 2020-2025 as a developer."
    )
    assert no_section["experience_years"] is None
    assert no_section["education_levels"] == []


def test_new_resume_heading_stops_prior_section_extraction():
    profile = extract_resume_profile(
        "Experience\n- 3 years of experience\nSkills:\n- Python\n"
        "Certifications:\n- AWS Certified Developer",
        ["python", "aws"],
    )
    assert profile["experience"] == ["3 years of experience"]
    assert profile["certifications"] == ["AWS Certified Developer"]


def test_explicit_job_requirements_and_responsibilities_are_extracted():
    result = extract_job_profile(
        "Responsibilities:\n- Build APIs with Python\n- Review code\n"
        "Required: 5 years of experience\nPreferred: Bachelor's degree",
        job_skills="PostgreSQL",
        vocabulary=["python", "postgresql"],
    )
    assert result["required_skills"] == ["postgresql"]
    assert result["technologies"] == ["postgresql", "python"]
    assert result["required_experience_years"] == 5
    assert result["required_education_level"] == "bachelor"
    assert result["responsibilities"] == ["Build APIs with Python", "Review code"]

    preferred_education = extract_job_profile(
        "Build data products.", job_education="Bachelor's degree preferred"
    )
    assert preferred_education["required_education_level"] == "bachelor"
    assert preferred_education["education_requirement_type"] == "preferred"


def test_unknown_candidate_experience_and_education_are_not_scored_as_absent():
    result = build_resume_job_match(
        "Python developer.\nExperience\n- Built services.\nEducation\n- Studied computing.",
        "5+ years of experience required.\nBachelor's degree required.",
        job_skills="Python, SQL",
    )
    assert result["required_skill_coverage"] == 50
    assert result["experience_status"] == "not_stated"
    assert result["education_status"] == "not_stated"
    assert result["candidate_experience_years"] is None
    assert result["candidate_education_level"] is None


def test_analyser_keeps_description_preferred_skills_out_of_required_coverage():
    result = analyse_resume(
        "Python developer",
        "Required skills: Python\nPreferred skills: SQL",
    )
    assert result["score"] == 50  # compatibility: prior keyword-overlap metric
    assert result["required_skills"] == ["python"]
    assert result["preferred_skills"] == ["sql"]
    assert result["required_skill_coverage"] == 100
    assert result["preferred_skill_coverage"] == 0


def test_dates_do_not_become_years_of_experience_and_empty_inputs_are_safe():
    result = build_resume_job_match(
        "Experience\n- Worked from 2018 to 2024.\nEducation\n- BSc",
        "A role with no explicit requirements.",
    )
    assert result["candidate_experience_years"] is None
    assert result["required_skill_coverage"] is None
    assert result["preferred_skill_coverage"] is None
    assert result["lexical_similarity"] >= 0

    malformed = build_resume_job_match(None, None, job_skills="  ")
    assert malformed["required_skill_coverage"] is None


def test_match_order_is_reproducible_and_missing_qualification_data_is_not_a_rank():
    complete = build_resume_job_match("Python SQL", "", job_skills="Python, SQL")
    partial = build_resume_job_match("Python", "", job_skills="Python, SQL")
    unknown = dict(partial, experience_status="not_stated", education_status="not_stated")
    below = dict(partial, experience_status="below", education_status="below")
    assert match_sort_key(complete) < match_sort_key(partial)
    assert match_sort_key(unknown) == match_sort_key(below)
    assert match_sort_key(partial) == match_sort_key(partial)
