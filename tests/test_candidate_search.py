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


def _render_find_candidates():
    from views import recruiter as recruiter_view

    recruiter_view.find_candidates()


def _candidate_result(total=1):
    return {
        "total": total,
        "page": 1,
        "limit": 20,
        "items": [
            {
                "id": 23,
                "category": "Engineering",
                "skills": ["python", "sql"],
                "snippet": "Synthetic resume preview text",
            }
        ] if total else [],
    }


def test_candidate_search_wrappers_send_repeatable_filter_parameters():
    expected_params = {
        "q": "backend",
        "category": "Engineering",
        "page": 2,
        "limit": 10,
        "skill_match": "any",
        "sort": "newest",
        "skills": ["Python", "SQL"],
    }
    with patch.object(api_client, "_request", return_value={}) as request:
        api_client.candidates(
            "backend",
            "Engineering",
            2,
            10,
            skills=["Python", "SQL"],
            skill_match="any",
            sort="newest",
        )
    request.assert_called_once_with(
        "GET", "/candidates", params=expected_params
    )

    with patch.object(api_client, "_request", return_value={}) as request:
        api_client.demo_candidates(
            "backend",
            "Engineering",
            2,
            10,
            skills=["Python", "SQL"],
            skill_match="any",
            sort="newest",
        )
    request.assert_called_once_with(
        "GET", "/candidates/demo", params=expected_params
    )


def test_search_ui_sends_multi_skill_filters_and_shows_active_result_feedback():
    result = _candidate_result(total=8)
    with patch.object(
        recruiter.api_client,
        "candidate_categories",
        return_value=["Engineering"],
    ), patch.object(
        recruiter.api_client, "candidates", return_value=result
    ) as search:
        app = AppTest.from_function(_render_find_candidates, default_timeout=10).run()
        app.text_input(key="cand_skills").set_value("Python, SQL, python").run()
        app.selectbox(key="cand_skill_match").set_value("any").run()
        app.selectbox(key="cand_sort").set_value("newest").run()

    assert app.exception == []
    search.assert_called()
    assert search.call_args.kwargs["skills"] == ["Python", "SQL"]
    assert search.call_args.kwargs["skill_match"] == "any"
    assert search.call_args.kwargs["sort"] == "newest"
    rendered = "\n".join(
        str(element.value)
        for collection in (app.caption, app.markdown, app.info)
        for element in collection
    )
    assert "8 candidate resume(s) match" in rendered
    assert "Skills (OR): Python, SQL" in rendered
    assert "Sorted by newest first" in rendered


def test_clear_filters_resets_search_state_and_page():
    result = _candidate_result()
    with patch.object(
        recruiter.api_client,
        "candidate_categories",
        return_value=["Engineering"],
    ), patch.object(recruiter.api_client, "candidates", return_value=result) as search:
        app = AppTest.from_function(_render_find_candidates, default_timeout=10).run()
        app.text_input(key="cand_query").set_value("backend").run()
        app.text_input(key="cand_skills").set_value("Python, SQL").run()
        app.session_state["cand_page"] = 4
        app.button(key="clear_candidate_filters").click().run()

    assert app.exception == []
    assert app.session_state["cand_query"] == ""
    assert app.session_state["cand_category"] == "All categories"
    assert app.session_state["cand_skills"] == ""
    assert app.session_state["cand_skill_match"] == "all"
    assert app.session_state["cand_sort"] == "relevance"
    assert app.session_state["cand_page"] == 1
    assert search.call_args.kwargs["q"] == ""
    assert search.call_args.kwargs["skills"] == []


def test_empty_and_api_error_states_are_clear():
    with patch.object(
        recruiter.api_client,
        "candidate_categories",
        return_value=[],
    ), patch.object(
        recruiter.api_client, "candidates", return_value=_candidate_result(total=0)
    ):
        empty_app = AppTest.from_function(
            _render_find_candidates, default_timeout=10
        ).run()

    assert empty_app.exception == []
    assert any(
        "No resumes matched these filters" in str(element.value)
        for element in empty_app.info
    )

    with patch.object(
        recruiter.api_client,
        "candidate_categories",
        return_value=[],
    ), patch.object(
        recruiter.api_client,
        "candidates",
        side_effect=ApiError("Synthetic invalid filter"),
    ):
        error_app = AppTest.from_function(
            _render_find_candidates, default_timeout=10
        ).run()

    assert error_app.exception == []
    assert any(
        "Synthetic invalid filter" in str(element.value)
        for element in error_app.error
    )


def test_demo_search_stays_separate_from_real_candidate_search():
    with patch.object(
        recruiter.api_client,
        "candidate_categories",
        return_value=["Engineering"],
    ), patch.object(
        recruiter.api_client,
        "demo_candidate_categories",
        return_value=["Engineering"],
    ), patch.object(
        recruiter.api_client, "candidates", return_value=_candidate_result()
    ) as real_search, patch.object(
        recruiter.api_client, "demo_candidates", return_value=_candidate_result()
    ) as demo_search:
        app = AppTest.from_function(_render_find_candidates, default_timeout=10).run()
        app.selectbox(key="cand_collection").set_value("Demo dataset").run()

    assert app.exception == []
    real_search.assert_called_once()
    demo_search.assert_called_once()
