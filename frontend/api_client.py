import os

import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000").rstrip("/")
TIMEOUT = 20


class ApiError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.message = message
        self.status = status


# ---------- session helpers ----------

def is_logged_in() -> bool:
    return bool(st.session_state.get("token"))


def logout() -> None:
    st.session_state.clear()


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


def register(email: str, password: str, role: str):
    return _request(
        "POST", "/auth/register", auth=False,
        json={"email": email, "password": password, "role": role},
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


def delete_job(job_id: int):
    return _request("DELETE", f"/jobs/{job_id}")


def applicants(job_id: int):
    return _request("GET", f"/jobs/{job_id}/applicants")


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


def history():
    return _request("GET", "/analysis/history")


# ---------- candidates & recruiter ----------

def candidate_categories():
    return _request("GET", "/candidates/categories")


def candidates(q="", category="", page=1, limit=20):
    return _request(
        "GET", "/candidates",
        params={"q": q, "category": category, "page": page, "limit": limit},
    )


def candidate_detail(resume_id: int):
    return _request("GET", f"/candidates/{resume_id}")


def recruiter_stats():
    return _request("GET", "/recruiter/stats")