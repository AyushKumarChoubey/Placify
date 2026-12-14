import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_ROOT = PROJECT_ROOT / "frontend"
if str(FRONTEND_ROOT) not in sys.path:
    sys.path.insert(0, str(FRONTEND_ROOT))

import api_client
from views import seeker


POLICY_V1 = {
    "purpose": "recruiter_search",
    "policy_version": "resume-search-v2",
    "notice": (
        "Revoking consent blocks new requests. Requests authorized before "
        "revocation may finish. Previously viewed or copied information cannot be recalled."
    ),
}


def _response(payload=None, *, status_code=200):
    content = b"" if status_code == 204 else b"{}"
    return SimpleNamespace(
        status_code=status_code,
        ok=200 <= status_code < 400,
        content=content,
        json=lambda: {"detail": payload} if status_code >= 400 else payload,
    )


def _render_my_resumes():
    import streamlit  # noqa: F401
    from views import seeker as seeker_view

    seeker_view.my_resumes()


def _render_resume_analyser():
    import streamlit  # noqa: F401
    from views import seeker as seeker_view

    seeker_view.resume_analyser()


def _render_session_probe():
    import streamlit as st
    import api_client as session_api_client

    st.write(
        "authenticated"
        if session_api_client.is_logged_in()
        else "login required"
    )


def _render_auth_page():
    from views import auth as auth_view

    auth_view.render()


def _page():
    return AppTest.from_function(_render_my_resumes, default_timeout=10).run()


def _message_text(app_test):
    return "\n".join(
        str(element.value)
        for collection in (
            app_test.title,
            app_test.header,
            app_test.subheader,
            app_test.markdown,
            app_test.caption,
            app_test.info,
            app_test.success,
            app_test.warning,
            app_test.error,
            app_test.code,
        )
        for element in collection
    )


def test_resume_api_wrappers_use_authenticated_contracts():
    cases = (
        (api_client.list_resumes, "GET", "/resumes", None),
        (lambda: api_client.create_resume("Engineering", "resume text"), "POST", "/resumes", {
            "category": "Engineering",
            "text": "resume text",
        }),
        (lambda: api_client.get_resume(17), "GET", "/resumes/17", None),
        (
            api_client.get_resume_consent_policy,
            "GET",
            "/resumes/consent-policy",
            None,
        ),
        (
            lambda: api_client.grant_resume_consent(
                17, "resume-search-v2", confirmed=True
            ),
            "POST",
            "/resumes/17/consent/grant",
            {"confirmed": True, "policy_version": "resume-search-v2"},
        ),
        (
            lambda: api_client.revoke_resume_consent(17),
            "POST",
            "/resumes/17/consent/revoke",
            None,
        ),
        (
            lambda: api_client.resume_consent_events(17),
            "GET",
            "/resumes/17/consent-events",
            None,
        ),
        (lambda: api_client.delete_resume(17), "DELETE", "/resumes/17", None),
    )
    mock_request = patch.object(
        api_client.requests, "request", side_effect=[_response({}) for _ in cases]
    )
    with patch.object(
        api_client, "_headers", return_value={"Authorization": "Bearer test-token"}
    ), mock_request as request:
        for call, method, path, body in cases:
            call()
            kwargs = request.call_args.kwargs
            assert request.call_args.args[:2] == (method, f"{api_client.API_URL}{path}")
            assert kwargs["headers"] == {"Authorization": "Bearer test-token"}
            if body is not None:
                assert kwargs["json"] == body
                assert "user_id" not in kwargs["json"]
            else:
                assert "json" not in kwargs
            request.reset_mock()


def test_delete_wrapper_handles_204_and_grant_requires_confirmation():
    with patch.object(api_client, "_headers", return_value={}), patch.object(
        api_client.requests, "request", return_value=_response(status_code=204)
    ) as request:
        assert api_client.delete_resume(9) is None
        assert request.call_args.args[0] == "DELETE"

    with patch.object(api_client.requests, "request") as request:
        with pytest.raises(ValueError, match="Explicit consent"):
            api_client.grant_resume_consent(
                9, "resume-search-v2", confirmed=False
            )
        request.assert_not_called()


def test_grant_409_surfaces_message_once_without_automatic_retry():
    response = _response(
        {
            "message": "Consent policy changed.",
            "current_policy_version": "resume-search-v3",
        },
        status_code=409,
    )
    with patch.object(api_client, "_headers", return_value={}), patch.object(
        api_client.requests, "request", return_value=response
    ) as request:
        with pytest.raises(api_client.ApiError) as error:
            api_client.grant_resume_consent(
                9, "resume-search-v2", confirmed=True
            )

    assert error.value.status == 409
    assert error.value.message == "Consent policy changed."
    assert request.call_count == 1


def test_401_keeps_existing_logout_and_rerun_behavior():
    response = _response("Invalid or expired token.", status_code=401)
    with patch.object(api_client, "_headers", return_value={}), patch.object(
        api_client.requests, "request", return_value=response
    ), patch.object(api_client, "logout") as logout, patch.object(
        api_client.st, "rerun"
    ) as rerun, patch.object(api_client.st, "session_state", {}):
        with pytest.raises(api_client.ApiError):
            api_client.list_resumes()

    logout.assert_called_once_with()
    rerun.assert_called_once_with()


def test_logout_clears_authentication_and_unsaved_resume_draft_state():
    session_state = {
        "token": "synthetic-token",
        "role": "seeker",
        "my_resume_draft_category": "Engineering",
        "my_resume_draft_other_category": "Research",
        "my_resume_draft_text": "Unsaved resume draft text",
        "my_resume_upload": object(),
        "_my_resume_parsed_file_id": "temporary-file-id",
        "_my_resume_clear_draft": False,
        "unrelated_session_value": "cleared by existing logout behavior",
        api_client.LEGACY_COOKIE_CLEARED_KEY: True,
    }

    response = SimpleNamespace(status_code=204)
    with patch.object(api_client.st, "session_state", session_state), patch.object(
        api_client.requests, "post", return_value=response
    ) as logout_request:
        api_client.logout()

    assert session_state == {api_client.LEGACY_COOKIE_CLEARED_KEY: True}
    assert not api_client.is_logged_in()
    assert logout_request.call_args.args == (f"{api_client.API_URL}/auth/logout",)
    assert logout_request.call_args.kwargs["headers"] == {
        "Authorization": "Bearer synthetic-token"
    }


def test_logout_clears_session_and_warns_when_api_is_unavailable():
    session_state = {
        "token": "synthetic-token",
        "role": "seeker",
        "my_resume_draft_text": "unsaved synthetic draft",
        "my_resume_upload": object(),
    }
    with patch.object(api_client.st, "session_state", session_state), patch.object(
        api_client.requests,
        "post",
        side_effect=api_client.requests.ConnectionError("synthetic outage"),
    ):
        assert api_client.logout() is False

    assert "token" not in session_state
    assert "my_resume_draft_text" not in session_state
    assert "my_resume_upload" not in session_state
    kind, message = session_state["_flash"]
    assert kind == "warning"
    assert "could not confirm server-side token revocation" in message


def test_logout_warns_when_api_reports_revocation_storage_failure():
    session_state = {"token": "synthetic-token", "role": "recruiter"}
    with patch.object(api_client.st, "session_state", session_state), patch.object(
        api_client.requests,
        "post",
        return_value=SimpleNamespace(status_code=503),
    ):
        assert api_client.logout() is False

    assert "token" not in session_state
    assert session_state["_flash"][0] == "warning"


def test_logout_revocation_warning_is_displayed_on_login_screen():
    app = AppTest.from_function(_render_auth_page, default_timeout=10)
    app.session_state["_flash"] = (
        "warning",
        "Placify could not confirm server-side token revocation.",
    )
    app.run()

    assert "could not confirm server-side token revocation" in _message_text(app)


def test_legacy_cookie_is_deleted_once_without_writing_a_token():
    session_state = {}
    with patch.object(api_client.st, "session_state", session_state), patch.object(
        api_client.components, "html"
    ) as html_component:
        api_client.clear_legacy_token_cookie_once()
        api_client.clear_legacy_token_cookie_once()

    assert session_state[api_client.LEGACY_COOKIE_CLEARED_KEY] is True
    html_component.assert_called_once()
    script = html_component.call_args.args[0]
    assert "placify_token=;" in script
    assert "max-age=0" in script
    assert "synthetic-token" not in script


def test_streamlit_session_survives_reruns_but_fresh_sessions_require_login():
    app = AppTest.from_function(_render_session_probe, default_timeout=10).run()
    app.session_state["token"] = "synthetic-server-session-token"
    app.run()
    assert "authenticated" in _message_text(app)

    app.run()
    assert "authenticated" in _message_text(app)

    fresh_session = AppTest.from_function(
        _render_session_probe, default_timeout=10
    ).run()
    assert "login required" in _message_text(fresh_session)

    app_source = (PROJECT_ROOT / "frontend" / "app.py").read_text()
    api_source = (FRONTEND_ROOT / "api_client.py").read_text()
    assert "clear_legacy_token_cookie_once()" in app_source
    assert "restore_session" not in app_source
    assert "st.context.cookies" not in api_source
    assert "max-age=3600" not in api_source


def test_empty_page_shows_current_policy_and_no_resume_text():
    with patch.object(seeker.api_client, "list_resumes", return_value=[]), patch.object(
        seeker.api_client, "get_resume_consent_policy", return_value=POLICY_V1
    ):
        app = _page()

    text = _message_text(app)
    assert "My Resumes" in text
    assert "no saved resumes" in text.lower()
    assert POLICY_V1["notice"] in text
    assert app.exception == []


def test_list_displays_metadata_but_never_resume_text_until_opened():
    rows = [
        {
            "id": 17,
            "category": "Engineering",
            "created_at": "2026-10-04T08:12:00Z",
            "search_enabled": False,
            "text": "LIST_MUST_NEVER_RENDER_THIS_PRIVATE_RESUME",
        }
    ]
    detail = {**rows[0], "text": "LIST_MUST_NEVER_RENDER_THIS_PRIVATE_RESUME"}
    with patch.object(seeker.api_client, "list_resumes", return_value=rows), patch.object(
        seeker.api_client, "get_resume_consent_policy", return_value=POLICY_V1
    ), patch.object(seeker.api_client, "get_resume", return_value=detail) as get_detail:
        app = _page()
        assert "Engineering" in _message_text(app)
        assert "2026-10-04" in _message_text(app)
        assert "Private · not searchable" in _message_text(app)
        assert "LIST_MUST_NEVER_RENDER_THIS_PRIVATE_RESUME" not in _message_text(app)
        get_detail.assert_not_called()

        app.button(key="resume_view_17").click().run()

    assert "LIST_MUST_NEVER_RENDER_THIS_PRIVATE_RESUME" in _message_text(app)
    get_detail.assert_called_once_with(17)


def test_saving_is_explicit_and_clears_draft_without_granting_consent():
    with patch.object(seeker.api_client, "list_resumes", return_value=[]), patch.object(
        seeker.api_client, "get_resume_consent_policy", return_value=POLICY_V1
    ), patch.object(seeker.api_client, "parse_resume") as parse_resume, patch.object(
        seeker.api_client, "create_resume", return_value={"id": 21}
    ) as create_resume, patch.object(
        seeker.api_client, "grant_resume_consent"
    ) as grant_consent:
        app = _page()
        app.text_area(key="my_resume_draft_text").set_value("Edited resume draft")
        app.run()
        parse_resume.assert_not_called()
        create_resume.assert_not_called()

        app.button(key="my_resume_save").click().run()

    create_resume.assert_called_once_with("General", "Edited resume draft")
    parse_resume.assert_not_called()
    grant_consent.assert_not_called()
    assert app.session_state.get("my_resume_draft_text", "") == ""


def test_file_selection_does_not_parse_or_save_until_explicit_actions():
    with patch.object(seeker.api_client, "list_resumes", return_value=[]), patch.object(
        seeker.api_client, "get_resume_consent_policy", return_value=POLICY_V1
    ), patch.object(seeker.api_client, "parse_resume", return_value={
        "text": "Extracted resume text",
        "characters": 21,
    }) as parse_resume, patch.object(
        seeker.api_client, "create_resume", return_value={"id": 21}
    ) as create_resume:
        app = _page()
        app.file_uploader[0].upload("resume.txt", b"resume bytes", "text/plain").run()
        parse_resume.assert_not_called()
        create_resume.assert_not_called()

        app.button(key="my_resume_extract").click().run()
        parse_resume.assert_called_once_with("resume.txt", b"resume bytes")
        assert app.text_area(key="my_resume_draft_text").value == "Extracted resume text"
        create_resume.assert_not_called()

        app.button(key="my_resume_save").click().run()

    create_resume.assert_called_once_with("General", "Extracted resume text")


def test_grant_confirmation_gates_request_and_revocation_refreshes_status():
    row = {
        "id": 17,
        "category": "Engineering",
        "created_at": "2026-10-04T08:12:00Z",
        "search_enabled": False,
    }
    consent_state = {"granted": False}

    def list_resumes():
        return [{**row, "search_enabled": consent_state["granted"]}]

    def grant_consent(*_args, **_kwargs):
        consent_state["granted"] = True

    def revoke_consent(_resume_id):
        consent_state["granted"] = False
        return {"changed": True}

    with patch.object(
        seeker.api_client, "list_resumes", side_effect=list_resumes
    ), patch.object(
        seeker.api_client, "get_resume_consent_policy", return_value=POLICY_V1
    ), patch.object(
        seeker.api_client, "grant_resume_consent", side_effect=grant_consent
    ) as grant, patch.object(
        seeker.api_client, "revoke_resume_consent", side_effect=revoke_consent
    ) as revoke:
        app = _page()
        assert app.button(key="resume_grant_17").disabled
        grant.assert_not_called()

        app.checkbox(key="resume_grant_confirm_17_resume-search-v2_0").check().run()
        assert not app.button(key="resume_grant_17").disabled
        app.button(key="resume_grant_17").click().run()
        grant.assert_called_once_with(
            17, "resume-search-v2", confirmed=True
        )
        assert "Searchable by recruiters" in _message_text(app)

        app.checkbox(key="resume_revoke_confirm_17").check().run()
        app.button(key="resume_revoke_17").click().run()
        revoke.assert_called_once_with(17)


def test_policy_409_refreshes_notice_and_requires_new_confirmation():
    row = {
        "id": 17,
        "category": "Engineering",
        "created_at": "2026-10-04T08:12:00Z",
        "search_enabled": False,
    }
    new_policy = {
        **POLICY_V1,
        "policy_version": "resume-search-v3",
        "notice": "Updated policy notice: fresh confirmation is required.",
    }
    with patch.object(seeker.api_client, "list_resumes", return_value=[row]), patch.object(
        seeker.api_client,
        "get_resume_consent_policy",
        side_effect=[POLICY_V1, POLICY_V1, POLICY_V1, new_policy, new_policy],
    ) as get_policy, patch.object(
        seeker.api_client,
        "grant_resume_consent",
        side_effect=api_client.ApiError("Consent policy changed.", 409),
    ) as grant:
        app = _page()
        app.checkbox(key="resume_grant_confirm_17_resume-search-v2_0").check().run()
        app.button(key="resume_grant_17").click().run()

        assert grant.call_count == 1
        assert get_policy.call_count == 5
        assert "Updated policy notice: fresh confirmation is required." in _message_text(app)
        app.checkbox(key="resume_grant_confirm_17_resume-search-v3_1").check().run()
        assert grant.call_count == 1


def test_deletion_requires_reviewed_history_and_confirmation():
    row = {
        "id": 17,
        "category": "Engineering",
        "created_at": "2026-10-04T08:12:00Z",
        "search_enabled": False,
    }
    events = [
        {
            "event_type": "granted",
            "purpose": "recruiter_search",
            "policy_version": "resume-search-v2",
            "occurred_at": "2026-10-04T08:15:00Z",
        }
    ]
    active = {"value": True}

    def list_resumes():
        return [row] if active["value"] else []

    def deactivate(_resume_id):
        active["value"] = False

    with patch.object(
        seeker.api_client, "list_resumes", side_effect=list_resumes
    ), patch.object(
        seeker.api_client, "get_resume_consent_policy", return_value=POLICY_V1
    ), patch.object(
        seeker.api_client, "resume_consent_events", return_value=events
    ) as get_events, patch.object(
        seeker.api_client, "delete_resume", side_effect=deactivate
    ) as delete_resume:
        app = _page()
        app.button(key="resume_delete_review_17").click().run()
        get_events.assert_called_once_with(17)
        assert "Recruiter search consent granted" in _message_text(app)
        delete_resume.assert_not_called()

        assert app.button(key="resume_delete_17").disabled
        app.checkbox(key="resume_delete_confirm_17_0").check().run()
        app.button(key="resume_delete_17").click().run()

    delete_resume.assert_called_once_with(17)


def test_resume_analyser_still_submits_and_renders_analysis():
    analysis = {
        "score": 75,
        "similarity": 68,
        "matched": ["Python", "SQL"],
        "missing": ["Docker"],
    }
    with patch.object(seeker.api_client, "history", return_value=[]), patch.object(
        seeker.api_client, "analyse", return_value=analysis
    ) as analyse:
        app = AppTest.from_function(
            _render_resume_analyser, default_timeout=10
        ).run()
        app.text_area(key="resume_input").set_value("Python and SQL experience")
        app.text_area(key="job_input").set_value("Python, SQL, Docker role")
        app.run()
        app.button[0].click().run()

    analyse.assert_called_once_with(
        "Python and SQL experience", "Python, SQL, Docker role", ""
    )
    text = _message_text(app)
    assert "Your resume insights" in text
    assert "75%" in text
    assert "Docker" in text
