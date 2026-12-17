import sys
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_ROOT = PROJECT_ROOT / "frontend"
if str(FRONTEND_ROOT) not in sys.path:
    sys.path.insert(0, str(FRONTEND_ROOT))

import api_client
from api_client import ApiError
from views import recruiter


def _render_manage_listings():
    from views import recruiter as recruiter_view

    recruiter_view.manage_listings()


def _render_candidate_search():
    from views import recruiter as recruiter_view

    recruiter_view.find_candidates()


def _message_text(app):
    return "\n".join(
        str(element.value)
        for collection in (
            app.title, app.header, app.subheader, app.markdown, app.caption,
            app.info, app.success, app.warning, app.error, app.code,
        )
        for element in collection
    )


def _job(status="Published"):
    return {
        "id": 81,
        "title": "Synthetic platform role",
        "company": "Synthetic company",
        "location": "Remote",
        "job_type": "Full-time",
        "skills": "Python, SQL",
        "description": "Synthetic description",
        "status": status,
    }


def _applicant():
    return {
        "application_id": 901,
        "seeker_id": 902,
        "name": "Synthetic Applicant",
        "email": "applicant@example.test",
        "headline": "Backend developer",
        "skills": "Python, SQL",
        "status": "Applied",
        "applied_at": "2026-12-14T09:30:00",
        "status_history": [
            {
                "from_status": None,
                "to_status": "Applied",
                "actor_role": "seeker",
                "occurred_at": "2026-12-14T09:30:00",
            }
        ],
    }


def test_applicant_tracking_loads_one_page_and_displays_history():
    data = {
        "total": 1,
        "page": 1,
        "limit": 20,
        "status_counts": {"Applied": 1, "Under review": 0},
        "items": [_applicant()],
    }
    with patch.object(recruiter.api_client, "my_jobs", return_value=[_job()]), patch.object(
        recruiter.api_client, "applicants", return_value=data
    ) as applicants_call:
        app = AppTest.from_function(_render_manage_listings, default_timeout=10).run()
        applicants_call.assert_not_called()
        app.checkbox(key="show_apps_81").check().run()

    assert app.exception == []
    applicants_call.assert_called_once_with(81, status=None, page=1, limit=20)
    rendered = "\n".join(
        str(element.value)
        for collection in (app.markdown, app.caption, app.info, app.error)
        for element in collection
    )
    assert "Synthetic Applicant" in rendered
    assert "Application submitted · Applied" in rendered
    assert "1 applicant(s) match this view" in rendered


def test_applicant_status_change_uses_allowed_transition_and_reports_api_error():
    data = {
        "total": 1,
        "page": 1,
        "limit": 20,
        "status_counts": {"Applied": 1},
        "items": [_applicant()],
    }
    with patch.object(recruiter.api_client, "my_jobs", return_value=[_job()]), patch.object(
        recruiter.api_client, "applicants", return_value=data
    ), patch.object(
        recruiter.api_client,
        "update_application",
        side_effect=ApiError("Synthetic transition conflict"),
    ) as update:
        app = AppTest.from_function(_render_manage_listings, default_timeout=10).run()
        app.checkbox(key="show_apps_81").check().run()
        app.selectbox(key="status_901").set_value("Under review").run()
        app.button(key="save_status_901").click().run()

    assert app.exception == []
    update.assert_called_once_with(901, "Under review")
    assert app.session_state["_flash"] == (
        "error", "Synthetic transition conflict"
    )


def test_closed_listing_requires_confirmation_and_never_deletes_automatically():
    with patch.object(recruiter.api_client, "my_jobs", return_value=[_job("Closed")]), patch.object(
        recruiter.api_client, "delete_job"
    ) as delete:
        app = AppTest.from_function(_render_manage_listings, default_timeout=10).run()

    assert app.exception == []
    delete.assert_not_called()
    delete_button = next(button for button in app.button if button.key == "remove_81")
    assert delete_button.disabled
    assert any(
        "Listings with applications cannot be deleted" in str(element.value)
        for element in app.caption
    )


def test_candidate_profile_is_anonymous_and_detail_fetch_requires_explicit_checkbox():
    results = {
        "total": 1,
        "page": 1,
        "limit": 20,
        "items": [{
            "id": 57,
            "category": "Engineering",
            "skills": ["Python"],
            "snippet": "Synthetic anonymous resume summary",
        }],
    }
    detail = {
        "id": 57,
        "category": "Engineering",
        "skills": ["Python"],
        "text": "Synthetic full resume text",
        "email": "private-candidate@example.test",
    }
    with patch.object(
        recruiter.api_client, "candidate_categories", return_value=["Engineering"]
    ), patch.object(
        recruiter.api_client, "candidates", return_value=results
    ), patch.object(
        recruiter.api_client, "candidate_detail", return_value=detail
    ) as get_detail, patch.object(
        recruiter.api_client, "demo_candidate_categories", return_value=["Engineering"]
    ), patch.object(
        recruiter.api_client, "demo_candidates", return_value=results
    ):
        app = AppTest.from_function(_render_candidate_search, default_timeout=10).run()
        get_detail.assert_not_called()
        before_open = "\n".join(str(element.value) for element in app.markdown)
        assert "Synthetic anonymous resume summary" not in before_open
        app.button(key="open_profile_candidate_57").click().run()
        get_detail.assert_not_called()
        opened_profile = "\n".join(str(element.value) for element in app.markdown)
        assert "Resume-derived profile" in opened_profile
        assert "Synthetic anonymous resume summary" not in opened_profile
        app.checkbox(key="full_candidate_57").check().run()

        assert app.exception == []
        get_detail.assert_called_once_with(57)
        rendered = "\n".join(str(element.value) for element in app.markdown)
        assert "Anonymous candidate profile" in rendered
        assert "Synthetic full resume text" in rendered
        assert "private-candidate@example.test" not in rendered

        app.selectbox(key="cand_collection").set_value("Demo dataset").run()
        assert app.session_state["candidate_profile_open_candidate_57"] is False
        assert app.session_state["full_candidate_57"] is False
        app.selectbox(key="cand_collection").set_value("Consented candidates").run()
        get_detail.assert_called_once_with(57)
        assert not any(
            checkbox.key == "full_candidate_57" for checkbox in app.checkbox
        )


def test_recruiter_job_lifecycle_api_client_paths_and_bodies():
    with patch.object(api_client, "_request", return_value={}) as request:
        api_client.update_job(81, {"title": "Updated role"})
    request.assert_called_once_with(
        "PATCH", "/jobs/81", json={"title": "Updated role"}
    )

    with patch.object(api_client, "_request", return_value={}) as request:
        api_client.update_job_status(81, "Closed")
    request.assert_called_once_with(
        "PATCH", "/jobs/81/status", json={"status": "Closed"}
    )

    with patch.object(api_client, "_request", return_value={}) as request:
        api_client.applicants(81, status="Interview", page=3, limit=10)
    request.assert_called_once_with(
        "GET",
        "/jobs/81/applicants",
        params={"page": 3, "limit": 10, "status": "Interview"},
    )

    with patch.object(api_client, "_request", return_value={}) as request:
        api_client.job_candidate_matches(81, page=2, limit=10)
    request.assert_called_once_with(
        "GET",
        "/jobs/81/candidate-matches",
        params={"page": 2, "limit": 10},
    )


def test_job_match_ui_is_opt_in_and_full_text_requires_a_separate_action():
    job = {
        "id": 81,
        "title": "Synthetic backend role",
        "company": "Example",
        "location": "Remote",
        "job_type": "Full-time",
        "skills": "Python, SQL",
        "description": "Build backend services.",
        "status": "Published",
    }
    matches = {
        "total": 1,
        "page": 1,
        "limit": 20,
        "ranking_method": "Explicit coverage",
        "items": [{
            "id": 57,
            "category": "Engineering",
            "required_skill_coverage": 50,
            "preferred_skill_coverage": None,
            "lexical_similarity": 20,
            "matched_required_skills": ["python"],
            "missing_required_skills": ["sql"],
            "matched_preferred_skills": [],
            "missing_preferred_skills": [],
            "candidate_experience_years": None,
            "required_experience_years": None,
            "experience_status": "not_required",
            "candidate_education_level": None,
            "required_education_level": None,
            "education_requirement_type": None,
            "education_status": "not_required",
            "explanations": ["Python is mentioned."],
        }],
    }
    detail = {
        "id": 57,
        "category": "Engineering",
        "skills": ["python"],
        "text": "Synthetic private resume text",
    }
    with patch.object(recruiter.api_client, "my_jobs", return_value=[job]), patch.object(
        recruiter.api_client, "job_candidate_matches", return_value=matches
    ) as get_matches, patch.object(
        recruiter.api_client, "candidate_detail", return_value=detail
    ) as get_detail:
        app = AppTest.from_function(_render_manage_listings, default_timeout=10).run()
        get_matches.assert_not_called()
        get_detail.assert_not_called()
        assert "Synthetic private resume text" not in _message_text(app)

        app.checkbox(key="show_job_matches_81").check().run()
        get_matches.assert_called_once_with(81, page=1, limit=20)
        assert "Synthetic private resume text" not in _message_text(app)
        get_detail.assert_not_called()

        app.checkbox(key="job_match_profile_81_57").check().run()
        get_detail.assert_not_called()
        app.checkbox(key="job_match_full_81_57").check().run()
        get_detail.assert_called_once_with(57)

    assert app.exception == []
    assert "Synthetic private resume text" in _message_text(app)


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([__file__]))
