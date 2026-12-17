import os

import requests
import streamlit as st
import streamlit.components.v1 as components

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000").rstrip("/")
TIMEOUT = 20
COOKIE = "placify_token"


class ApiError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.message = message
        self.status = status


# ---------- session and cookie helpers ----------

def _js(code: str) -> None:
    """Run a tiny script that sets a cookie on the main page."""
    components.html(
        f"<script>window.parent.document.cookie='{code}';</script>", height=0
    )


def restore_session() -> None:
    """Once per browser session: log in again from the saved cookie."""
    if st.session_state.get("_restored"):
        return
    st.session_state["_restored"] = True
    if st.session_state.get("token"):
        return

    token = st.context.cookies.get(COOKIE)
    if not token:
        return

    try:
        r = requests.get(
            f"{API_URL}/auth/me",
            headers={"Authorization": f"Bearer {token}"},
            timeout=TIMEOUT,
        )
    except requests.RequestException:
        return

    if r.ok:
        user = r.json()
        st.session_state["token"] = token
        st.session_state["role"] = user["role"]
        st.session_state["email"] = user["email"]


def sync_cookie() -> None:
    """Keep the browser cookie matching the login state. Call on every run."""
    token = st.session_state.get("token")

    if token:
        if st.session_state.get("_cookie_token") != token:
            st.session_state["_cookie_token"] = token
            _js(f"{COOKIE}={token}; path=/; max-age=3600; SameSite=Lax")
    else:
        # Not logged in: make sure no stale cookie is left behind
        st.session_state.pop("_cookie_token", None)
        _js(
            f"{COOKIE}=; path=/; max-age=0; "
            "expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Lax"
        )


def is_logged_in() -> bool:
    return bool(st.session_state.get("token"))


def logout() -> None:
    # Attempt server-side logout to invalidate refresh token family
    try:
        token = st.session_state.get("token")
        if token:
            requests.post(
                f"{API_URL}/auth/logout",
                headers={"Authorization": f"Bearer {token}"},
                timeout=TIMEOUT,
            )
    except Exception:
        pass
    st.session_state.clear()
    st.session_state["_restored"] = True  # do not auto-login again


def _headers() -> dict:
    token = st.session_state.get("token")
    return {"Authorization": f"Bearer {token}"} if token else {}


def _request(method: str, path: str, *, auth: bool = True, **kwargs):
    try:
        response = requests.request(
            method,
            f"{API_URL}{path}",
            headers=_headers() if auth else {},
            timeout=TIMEOUT,
            **kwargs,
        )
    except requests.ConnectionError:
        raise ApiError(
            "Cannot reach the Placify server. Is the backend running?"
        )
    except requests.Timeout:
        raise ApiError("The server took too long to respond.")

    if response.status_code == 401 and auth:
        logout()
        st.session_state["_flash"] = (
            "warning", "Your session expired. Please log in again."
        )
        st.rerun()

    if not response.ok:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = None

        if isinstance(detail, dict):
            detail = detail.get("message") or detail.get("detail") or str(detail)

        if isinstance(detail, list):  # FastAPI validation errors
            detail = "; ".join(
                f"{'.'.join(str(p) for p in d.get('loc', [])[1:])}: "
                f"{d.get('msg', 'invalid')}"
                for d in detail
            )

        raise ApiError(
            detail or f"Request failed ({response.status_code}).",
            response.status_code,
        )

    if response.status_code == 204 or not response.content:
        return None
    return response.json()


# ---------- auth ----------

def login(email: str, password: str) -> None:
    data = _request(
        "POST", "/auth/login", auth=False,
        data={"username": email, "password": password},
    )
    st.session_state["token"] = data["access_token"]
    st.session_state["role"] = data["role"]
    st.session_state["email"] = email.lower()


def register(email: str, password: str):
    return _request(
        "POST", "/auth/register", auth=False,
        json={"email": email, "password": password},
    )


# ---------- profiles ----------

def get_seeker_profile():
    return _request("GET", "/profiles/seeker")


def save_seeker_profile(profile: dict):
    return _request("PUT", "/profiles/seeker", json=profile)


def get_recruiter_profile():
    return _request("GET", "/profiles/recruiter")


def save_recruiter_profile(profile: dict):
    return _request("PUT", "/profiles/recruiter", json=profile)


# ---------- jobs ----------

def search_jobs(q="", location="", page=1, limit=10):
    return _request(
        "GET", "/jobs", auth=False,
        params={"q": q, "location": location, "page": page, "limit": limit},
    )


def create_job(job: dict):
    return _request("POST", "/jobs", json=job)


def my_jobs():
    return _request("GET", "/jobs/mine")


def update_job(job_id: int, changes: dict):
    return _request("PATCH", f"/jobs/{job_id}", json=changes)


def update_job_status(job_id: int, status: str):
    return _request(
        "PATCH", f"/jobs/{job_id}/status", json={"status": status}
    )


def delete_job(job_id: int):
    return _request("DELETE", f"/jobs/{job_id}")


def applicants(job_id: int, status=None, page=1, limit=20):
    params = {"page": page, "limit": limit}
    if status:
        params["status"] = status
    return _request("GET", f"/jobs/{job_id}/applicants", params=params)


def job_candidate_matches(job_id: int, page=1, limit=20):
    return _request(
        "GET",
        f"/jobs/{job_id}/candidate-matches",
        params={"page": page, "limit": limit},
    )


# ---------- applications ----------

def apply_to_job(job_id: int):
    return _request("POST", f"/jobs/{job_id}/apply")


def my_applications():
    return _request("GET", "/applications/me")


def update_application(application_id: int, status: str):
    return _request(
        "PATCH", f"/applications/{application_id}", json={"status": status}
    )


# ---------- analysis ----------

def analyse(resume_text: str, job_text: str, required_skills: str = ""):
    return _request(
        "POST", "/analysis/resume-job",
        json={
            "resume_text": resume_text,
            "job_text": job_text,
            "required_skills": required_skills or None,
        },
    )


def parse_resume(filename: str, data: bytes):
    return _request(
        "POST", "/analysis/parse-resume",
        files={"file": (filename, data)},
    )


def history():
    return _request("GET", "/analysis/history")


# ---------- candidate resumes ----------

def list_resumes():
    return _request("GET", "/resumes")


def create_resume(category: str, text: str):
    return _request(
        "POST",
        "/resumes",
        json={"category": category, "text": text},
    )


def get_resume(resume_id: int):
    return _request("GET", f"/resumes/{resume_id}")


def get_resume_consent_policy():
    return _request("GET", "/resumes/consent-policy")


def grant_resume_consent(
    resume_id: int, policy_version: str, *, confirmed: bool
):
    if not confirmed:
        raise ValueError("Explicit consent confirmation is required.")
    return _request(
        "POST",
        f"/resumes/{resume_id}/consent/grant",
        json={"confirmed": True, "policy_version": policy_version},
    )


def revoke_resume_consent(resume_id: int):
    return _request("POST", f"/resumes/{resume_id}/consent/revoke")


def resume_consent_events(resume_id: int):
    return _request("GET", f"/resumes/{resume_id}/consent-events")


def delete_resume(resume_id: int):
    return _request("DELETE", f"/resumes/{resume_id}")


# ---------- candidates and recruiter ----------

def candidate_categories():
    return _request("GET", "/candidates/categories")


def demo_candidate_categories():
    return _request("GET", "/candidates/demo/categories")


def candidates(
    q="", category="", page=1, limit=20, *, skills=None,
    skill_match="all", sort="relevance",
):
    params = {
        "q": q,
        "category": category,
        "page": page,
        "limit": limit,
        "skill_match": skill_match,
        "sort": sort,
    }
    if skills:
        params["skills"] = skills
    return _request(
        "GET", "/candidates",
        params=params,
    )


def demo_candidates(
    q="", category="", page=1, limit=20, *, skills=None,
    skill_match="all", sort="relevance",
):
    params = {
        "q": q,
        "category": category,
        "page": page,
        "limit": limit,
        "skill_match": skill_match,
        "sort": sort,
    }
    if skills:
        params["skills"] = skills
    return _request(
        "GET", "/candidates/demo",
        params=params,
    )


def candidate_detail(resume_id: int):
    return _request("GET", f"/candidates/{resume_id}")


def demo_candidate_detail(resume_id: int):
    return _request("GET", f"/candidates/demo/{resume_id}")


def recruiter_stats():
    return _request("GET", "/recruiter/stats")
