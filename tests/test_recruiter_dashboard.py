import sys
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_ROOT = PROJECT_ROOT / "frontend"
if str(FRONTEND_ROOT) not in sys.path:
    sys.path.insert(0, str(FRONTEND_ROOT))

from api_client import ApiError
from views import recruiter


def _render_dashboard():
    from views import recruiter as recruiter_view

    recruiter_view.dashboard()


def _job(job_id=1, **overrides):
    job = {
        "id": job_id,
        "title": f"Synthetic role {job_id}",
        "company": "Example Test Company",
        "location": "Remote",
        "source": "posted",
        "created_at": "2026-12-14T09:30:00",
    }
    job.update(overrides)
    return job


def _all_rendered_text(app):
    collections = (
        app.markdown,
        app.subheader,
        app.caption,
        app.info,
        app.warning,
        app.error,
    )
    rendered = [
        str(element.value)
        for collection in collections
        for element in collection
    ]
    rendered.extend(str(getattr(button, "label", button.value)) for button in app.button)
    return "\n".join(rendered)


def test_populated_dashboard_shows_scoped_metrics_recent_jobs_and_navigation():
    stats = {"listings": 6, "applications": 13, "searchable_resumes": 42}
    jobs = [_job(job_id=index) for index in range(1, 7)]

    with patch.object(
        recruiter.api_client, "recruiter_stats", return_value=stats
    ) as stats_call, patch.object(
        recruiter.api_client, "my_jobs", return_value=jobs
    ) as jobs_call, patch.object(
        recruiter.api_client, "applicants"
    ) as applicants_call, patch.object(
        recruiter.st, "spinner", wraps=recruiter.st.spinner
    ) as spinner_call:
        app = AppTest.from_function(_render_dashboard, default_timeout=10).run()

    rendered = _all_rendered_text(app)
    assert app.exception == []
    assert "YOUR JOB LISTINGS" in rendered
    assert "APPLICATIONS TO YOUR LISTINGS" in rendered
    assert "SEARCHABLE RESUMES ACROSS PLACIFY" in rendered
    assert "Active resumes whose owners currently allow recruiter search." in rendered
    assert "Synthetic role 1" in rendered
    assert "Synthetic role 5" in rendered
    assert "Synthetic role 6" not in rendered
    assert "Example Test Company · Remote" in rendered
    assert "Status: Published" in rendered
    assert "Created Dec 14, 2026" in rendered
    assert "Manage all listings" in rendered
    assert "Create a listing" in rendered
    stats_call.assert_called_once_with()
    jobs_call.assert_called_once_with()
    applicants_call.assert_not_called()
    spinner_call.assert_called_once()


def test_empty_dashboard_shows_create_listing_action():
    with patch.object(
        recruiter.api_client,
        "recruiter_stats",
        return_value={"listings": 0, "applications": 0, "searchable_resumes": 0},
    ), patch.object(recruiter.api_client, "my_jobs", return_value=[]):
        app = AppTest.from_function(_render_dashboard, default_timeout=10).run()

    rendered = _all_rendered_text(app)
    assert app.exception == []
    assert "You have no job listings yet. Create one to start hiring." in rendered
    assert "Create your first listing" in rendered


def test_dashboard_reports_both_api_failures_without_crashing():
    with patch.object(
        recruiter.api_client,
        "recruiter_stats",
        side_effect=ApiError("Synthetic metrics outage"),
    ), patch.object(
        recruiter.api_client,
        "my_jobs",
        side_effect=ApiError("Synthetic listings outage"),
    ):
        app = AppTest.from_function(_render_dashboard, default_timeout=10).run()

    rendered = _all_rendered_text(app)
    assert app.exception == []
    assert "Dashboard metrics are unavailable: Synthetic metrics outage" in rendered
    assert "Your job listings are unavailable: Synthetic listings outage" in rendered


def test_dashboard_keeps_listings_visible_when_metrics_api_fails():
    with patch.object(
        recruiter.api_client,
        "recruiter_stats",
        side_effect=ApiError("Synthetic metrics outage"),
    ), patch.object(
        recruiter.api_client, "my_jobs", return_value=[_job(job_id=71)]
    ):
        app = AppTest.from_function(_render_dashboard, default_timeout=10).run()

    rendered = _all_rendered_text(app)
    assert app.exception == []
    assert "Dashboard metrics are unavailable: Synthetic metrics outage" in rendered
    assert "Synthetic role 71" in rendered
    assert "Your job listings are unavailable" not in rendered


def test_dashboard_keeps_metrics_visible_when_listings_api_fails():
    with patch.object(
        recruiter.api_client,
        "recruiter_stats",
        return_value={"listings": 3, "applications": 8, "searchable_resumes": 17},
    ), patch.object(
        recruiter.api_client,
        "my_jobs",
        side_effect=ApiError("Synthetic listings outage"),
    ):
        app = AppTest.from_function(_render_dashboard, default_timeout=10).run()

    rendered = _all_rendered_text(app)
    assert app.exception == []
    assert "YOUR JOB LISTINGS" in rendered
    assert "APPLICATIONS TO YOUR LISTINGS" in rendered
    assert "Your job listings are unavailable: Synthetic listings outage" in rendered
