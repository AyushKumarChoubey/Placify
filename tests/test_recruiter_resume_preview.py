import html
import sys
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_ROOT = PROJECT_ROOT / "frontend"
if str(FRONTEND_ROOT) not in sys.path:
    sys.path.insert(0, str(FRONTEND_ROOT))

from styles import CSS
from views import recruiter


SYNTHETIC_RESUME_TEXT = (
    "SYNTHETIC RESUME PREVIEW: Ada Lovelace\n"
    "Python · SQL · systems design\n"
    "<script>not executable resume text</script>"
)


def _render_find_candidates():
    from views import recruiter as recruiter_view

    recruiter_view.find_candidates()


def test_full_resume_preview_renders_synthetic_text_with_readable_safe_styling():
    search_result = {
        "total": 1,
        "page": 1,
        "limit": 20,
        "items": [
            {
                "id": 73,
                "category": "Engineering",
                "skills": ["Python", "SQL"],
                "snippet": "Synthetic resume snippet",
            }
        ],
    }
    detail = {
        **search_result["items"][0],
        "text": SYNTHETIC_RESUME_TEXT,
    }

    with patch.object(
        recruiter.api_client,
        "candidate_categories",
        return_value=["Engineering"],
    ), patch.object(
        recruiter.api_client, "candidates", return_value=search_result
    ), patch.object(
        recruiter.api_client, "candidate_detail", return_value=detail
    ) as get_detail:
        app = AppTest.from_function(_render_find_candidates, default_timeout=10).run()
        app.button(key="open_profile_candidate_73").click().run()
        app.checkbox(key="full_candidate_73").check().run()

    rendered = "\n".join(str(element.value) for element in app.markdown)
    assert SYNTHETIC_RESUME_TEXT.splitlines()[0] in rendered
    assert html.escape(SYNTHETIC_RESUME_TEXT) in rendered
    assert "<script>not executable resume text</script>" not in rendered
    get_detail.assert_called_once_with(73)
    assert app.exception == []

    assert ".resume-preview {" in CSS
    assert "color: var(--text) !important" in CSS
    assert "background: var(--surface)" in CSS
    assert "max-height: 420px" in CSS
    assert "overflow: auto" in CSS
    assert "white-space: pre-wrap" in CSS
    assert "overflow-wrap: anywhere" in CSS


def test_empty_detail_response_shows_feedback_instead_of_blank_preview():
    search_result = {
        "total": 1,
        "page": 1,
        "limit": 20,
        "items": [
            {
                "id": 74,
                "category": "Engineering",
                "skills": ["Python"],
                "snippet": "Synthetic resume snippet",
            }
        ],
    }

    with patch.object(
        recruiter.api_client,
        "candidate_categories",
        return_value=["Engineering"],
    ), patch.object(
        recruiter.api_client, "candidates", return_value=search_result
    ), patch.object(
        recruiter.api_client, "candidate_detail", return_value={"text": "  "}
    ):
        app = AppTest.from_function(_render_find_candidates, default_timeout=10).run()
        app.button(key="open_profile_candidate_74").click().run()
        app.checkbox(key="full_candidate_74").check().run()

    assert any(
        "full resume text is unavailable" in str(element.value).lower()
        for element in app.warning
    )
    assert app.exception == []
