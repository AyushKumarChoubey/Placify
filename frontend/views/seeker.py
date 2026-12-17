import streamlit as st

import api_client
from api_client import ApiError
from components import (
    flash, metric_card, nav_button, pager, render_chips, render_hero,
    reset_page_on_change, short_text,
)

RESUME_CATEGORIES = (
    "General",
    "Software Engineering",
    "Data Science",
    "Product Management",
    "Design",
    "Other",
)
MAX_RESUME_UPLOAD_MB = 5


# ---------------------------------------------------------
# HOME
# ---------------------------------------------------------

def home():
    render_hero(
        "YOUR CAREER, WITH CLARITY",
        "Your next opportunity starts here.",
        "Explore jobs, review your resume, and organise your job "
        "search in one place.",
        ["Resume insights", "Job discovery", "Application tracking"],
    )

    try:
        total_jobs = api_client.search_jobs(limit=1)["total"]
        applications = api_client.my_applications()
        profile = api_client.get_seeker_profile()
    except ApiError as error:
        st.error(error.message)
        return

    c1, c2, c3 = st.columns(3, gap="large")
    metric_card(c1, "AVAILABLE JOBS", f"{total_jobs:,}")
    metric_card(c2, "APPLICATIONS TRACKED", len(applications))
    metric_card(
        c3, "PROFILE STATUS", "Started" if profile["name"] else "Not set"
    )

    st.write("")
    left, right = st.columns(2, gap="large")

    with left:
        with st.container(border=True):
            st.markdown("### 📄 Understand your resume")
            st.write(
                "Compare your resume with a target job, find matching "
                "skills and identify potential gaps."
            )
            nav_button("Analyse my resume", "Resume Analyser", "home_analyse")

    with right:
        with st.container(border=True):
            st.markdown("### 🔎 Explore opportunities")
            st.write("Search imported listings and jobs posted by recruiters.")
            nav_button("Explore jobs", "Find Jobs", "home_jobs")


# ---------------------------------------------------------
# RESUME ANALYSER
# ---------------------------------------------------------

def resume_analyser():
    render_hero(
        "RESUME INTELLIGENCE",
        "Make your skills stand out.",
        "Upload or paste your resume and compare it with a job "
        "description. Placify shows keyword matches and skill gaps.",
        ["Resume review", "Skill matching", "Improvement insights"],
    )

    left, right = st.columns(2, gap="large")

    with left:
        with st.container(border=True):
            st.markdown("### 📄 Your resume")

            uploaded = st.file_uploader(
                "Upload a resume (PDF, DOCX or TXT)",
                type=["pdf", "docx", "txt"],
                key="resume_file",
                max_upload_size=MAX_RESUME_UPLOAD_MB,
            )
            if uploaded is not None:
                if st.session_state.get("_parsed_file") != uploaded.file_id:
                    try:
                        with st.spinner("Reading file..."):
                            result = api_client.parse_resume(
                                uploaded.name, uploaded.getvalue()
                            )
                        st.session_state["resume_input"] = result["text"]
                        st.session_state["_parsed_file"] = uploaded.file_id
                        st.success(
                            f"Loaded {result['characters']:,} characters."
                        )
                    except ApiError as error:
                        st.error(error.message)
            st.caption(
                "The text appears below. You can edit it before analysing."
            )

            resume_text = st.text_area(
                "Resume text", height=250, key="resume_input",
                placeholder="Paste your resume text here...",
            )

    with right:
        with st.container(border=True):
            st.markdown("### 💼 Target job")
            job_text = st.text_area(
                "Job description", height=250, key="job_input",
                placeholder="Paste the target job description here...",
            )

    required_input = st.text_input(
        "Required skills (optional, comma-separated)",
        placeholder="Python, SQL, HTML, CSS",
        key="required_input",
    )

    if st.button("✦ Analyse Resume", type="primary", width="stretch"):
        if not resume_text.strip() or not job_text.strip():
            st.warning("Please provide both your resume and a job description.")
        else:
            try:
                with st.spinner("Analysing..."):
                    st.session_state["last_analysis"] = api_client.analyse(
                        resume_text, job_text, required_input
                    )
            except ApiError as error:
                st.error(error.message)

    analysis = st.session_state.get("last_analysis")

    if analysis:
        st.divider()
        st.markdown("## Your resume insights")

        required_coverage = analysis.get("required_skill_coverage")
        if "required_skill_coverage" not in analysis:
            # Keep the previous analysis response usable during a rolling
            # frontend/backend restart or when rendering older saved fixtures.
            required_coverage = analysis.get("score")
        preferred_coverage = analysis.get("preferred_skill_coverage")
        a, b, c, d = st.columns(4, gap="medium")
        metric_card(
            a, "REQUIRED SKILL COVERAGE",
            f"{required_coverage}%" if required_coverage is not None else "—",
        )
        metric_card(
            b, "PREFERRED SKILL COVERAGE",
            f"{preferred_coverage}%" if preferred_coverage is not None else "—",
        )
        metric_card(c, "LEXICAL TEXT SIMILARITY", f"{analysis['similarity']}%")
        explicit_skills = analysis.get("resume_profile", {}).get(
            "skills", analysis.get("resume_skills", [])
        )
        metric_card(d, "EXPLICIT SKILLS FOUND", len(explicit_skills))

        if required_coverage is not None:
            st.progress(min(max(required_coverage, 0), 100) / 100)
        else:
            st.caption("No required skills were identified in the supplied job details.")

        left, right = st.columns(2, gap="large")
        with left:
            with st.container(border=True):
                st.markdown("### ✅ Matching skills")
                render_chips(analysis["matched"])
        with right:
            with st.container(border=True):
                st.markdown("### 🌱 Skills not found in the resume text")
                gaps = analysis.get("missing_required_skills", analysis["missing"])
                render_chips(gaps, "gap-chip")

        preferred_gaps = analysis.get("missing_preferred_skills", [])
        if preferred_gaps:
            with st.expander("Preferred skills not found in the resume text"):
                render_chips(preferred_gaps, "gap-chip")

        explanations = analysis.get("explanations", [])
        if explanations:
            with st.expander("How this comparison was made"):
                job_profile = analysis.get("job_profile", {})
                if job_profile.get("required_skills"):
                    st.markdown("**Required skills identified**")
                    render_chips(job_profile["required_skills"])
                if job_profile.get("preferred_skills"):
                    st.markdown("**Preferred skills identified**")
                    render_chips(job_profile["preferred_skills"])
                if job_profile.get("responsibilities"):
                    st.markdown("**Responsibilities found in the job text**")
                    for line in job_profile["responsibilities"]:
                        st.write(f"- {line}")
                for explanation in explanations:
                    st.write(f"- {explanation}")
                profile = analysis.get("resume_profile", {})
                experience_years = profile.get("experience_years")
                if experience_years is not None:
                    st.caption(
                        f"The resume text explicitly states {experience_years:g} "
                        "years of experience."
                    )
                for section_key, label in (
                    ("experience", "Experience"),
                    ("education", "Education"),
                    ("certifications", "Certifications"),
                    ("projects", "Projects"),
                    ("achievements", "Achievements"),
                ):
                    lines = profile.get(section_key) or []
                    if lines:
                        st.markdown(f"**{label} section text**")
                        for line in lines:
                            st.write(f"- {line}")

        st.caption(
            "Skill coverage counts explicit mentions and known aliases. Text "
            "similarity is lexical TF-IDF, not semantic understanding. Missing "
            "resume details are unknown, not proof that a qualification is absent. "
            "These measures are not a hiring probability or recommendation."
        )

    with st.expander("My recent analyses"):
        try:
            rows = api_client.history()
        except ApiError as error:
            st.error(error.message)
            rows = []

        if not rows:
            st.caption("No analyses saved yet.")
        else:
            st.dataframe(
                [
                    {
                        "Date": (r.get("created_at") or "")[:16].replace("T", " "),
                        "Match %": r["score"],
                        "Matched": ", ".join(r["matched"]),
                        "Missing": ", ".join(r["missing"]),
                    }
                    for r in rows
                ],
                width="stretch",
                hide_index=True,
            )


# ---------------------------------------------------------
# FIND JOBS
# ---------------------------------------------------------

def _job_card(job: dict, applied_ids: set):
    with st.container(border=True):
        st.markdown(f"### 💼 {job['title']}")

        line = (
            f"**{job['company'] or 'Company not specified'}** · "
            f"{short_text(job['location'], 120) or 'Location not specified'}"
        )
        if job.get("job_type"):
            line += f" · {job['job_type']}"
        st.markdown(line)

        meta = []
        if job.get("experience"):
            meta.append(f"Experience: {short_text(job['experience'], 60)}")
        if job.get("education"):
            meta.append(f"Education: {short_text(job['education'], 60)}")
        if job.get("pay"):
            meta.append(f"Pay: {short_text(job['pay'], 60)}")
        if job.get("industry"):
            meta.append(f"Industry: {short_text(job['industry'], 60)}")
        if meta:
            st.caption(" · ".join(meta))

        if job["skills"]:
            st.write(f"**Skills:** {short_text(job['skills'], 350)}")

        if job["description"]:
            with st.expander("View job description"):
                st.write(short_text(job["description"], 3000))

        if job["source"] == "naukri_csv":
            st.caption(
                "Imported sample listing. Applications are not sent to "
                "the employer."
            )

        if job["id"] in applied_ids:
            st.button(
                "Application recorded", key=f"applied_{job['id']}",
                disabled=True,
            )
        elif st.button(
            "Apply for this role", key=f"apply_{job['id']}", type="primary"
        ):
            try:
                api_client.apply_to_job(job["id"])
                flash("Application recorded. Track it in My Applications.")
            except ApiError as error:
                if error.status == 409:
                    flash("You've already applied to this role.", "info")
                else:
                    flash(error.message, "error")
            st.rerun()


def find_jobs():
    render_hero(
        "OPPORTUNITIES FOR YOU",
        "Find a role worth applying for.",
        "Search imported listings and jobs published by recruiters on "
        "Placify.",
        ["Job search", "Skill discovery", "Application tracking"],
    )

    c1, c2, c3 = st.columns([3, 2, 1], gap="medium")
    search = c1.text_input(
        "Search jobs", placeholder="Job title, company, skill or keyword"
    )
    location = c2.text_input(
        "Location", placeholder="e.g. Hyderabad, Kolkata, Remote"
    )
    limit = c3.selectbox("Per page", [10, 20, 50])

    search, location = search.strip(), location.strip()
    page_no = reset_page_on_change("jobs_page", (search, location, limit))

    try:
        data = api_client.search_jobs(search, location, page_no, limit)
        applied_ids = {a["job_id"] for a in api_client.my_applications()}
    except ApiError as error:
        st.error(error.message)
        return

    st.caption(f"{data['total']:,} listing(s) match your search.")

    if not data["items"]:
        st.info("No jobs match those filters. Try a broader search.")
        return

    for job in data["items"]:
        _job_card(job, applied_ids)

    if data["total"] > limit:
        pager("jobs_page", data["total"], limit)


# ---------------------------------------------------------
# MY APPLICATIONS
# ---------------------------------------------------------

def my_applications():
    render_hero(
        "YOUR JOB SEARCH",
        "Keep every application in view.",
        "Review your applications. Recruiters update the status as they "
        "review you.",
        ["Application tracking", "Status overview", "Stay organised"],
    )

    try:
        applications = api_client.my_applications()
    except ApiError as error:
        st.error(error.message)
        return

    active = [
        a for a in applications if a["status"] not in ("Rejected", "Withdrawn")
    ]

    c1, c2 = st.columns(2, gap="large")
    metric_card(c1, "APPLICATIONS", len(applications))
    metric_card(c2, "STILL ACTIVE", len(active))

    if not applications:
        st.info("No applications yet. Visit Find Jobs to get started.")
        return

    for application in applications:
        with st.container(border=True):
            st.markdown(f"### {application['title']}")
            st.write(application["company"])
            applied = (application.get("applied_at") or "")[:10]
            st.caption(
                f"Status: {application['status']}"
                + (f" · Applied on {applied}" if applied else "")
            )

            with st.expander("Status history"):
                events = application.get("status_history", [])
                if not events:
                    st.caption(
                        "No history was recorded before status tracking was introduced."
                    )
                for event in events:
                    when = (event.get("occurred_at") or "")[:16].replace("T", " ")
                    transition = (
                        f"{event['from_status']} → {event['to_status']}"
                        if event.get("from_status")
                        else f"Application submitted · {event['to_status']}"
                    )
                    st.caption(
                        " · ".join(
                            part for part in (
                                transition, event.get("actor_role", ""), when
                            ) if part
                        )
                    )

            if application["status"] not in ("Withdrawn", "Rejected"):
                if st.button(
                    "Withdraw application",
                    key=f"withdraw_{application['id']}",
                ):
                    try:
                        api_client.update_application(
                            application["id"], "Withdrawn"
                        )
                        flash("Application withdrawn.", "info")
                    except ApiError as error:
                        flash(error.message, "error")
                    st.rerun()


# ---------------------------------------------------------
# MY PROFILE
# ---------------------------------------------------------

def my_profile():
    render_hero(
        "YOUR PROFESSIONAL IDENTITY",
        "Build your Placify profile.",
        "Recruiters see your name, headline and skills when you apply.",
        ["Professional profile", "Skills", "Career preferences"],
    )

    try:
        profile = api_client.get_seeker_profile()
    except ApiError as error:
        st.error(error.message)
        return

    with st.form("seeker_profile_form"):
        name = st.text_input("Full name", value=profile["name"])
        st.text_input(
            "Email address", value=st.session_state.get("email", ""),
            disabled=True,
        )
        headline = st.text_input(
            "Professional headline", value=profile["headline"],
            placeholder="e.g. Final-year CSE student | Aspiring developer",
        )
        skills = st.text_area(
            "Skills", value=profile["skills"],
            placeholder="Python, Java, SQL, HTML, CSS...",
        )
        location = st.text_input(
            "Preferred location", value=profile["location"],
            placeholder="e.g. Kolkata, Hyderabad, Remote",
        )
        saved = st.form_submit_button(
            "Save profile", type="primary", width="stretch"
        )

    if saved:
        try:
            api_client.save_seeker_profile({
                "name": name, "headline": headline,
                "skills": skills, "location": location,
            })
            st.success("Profile saved.")
        except ApiError as error:
            st.error(error.message)


# ---------------------------------------------------------
# MY RESUMES AND PRIVACY
# ---------------------------------------------------------

def _api_error_text(error: ApiError) -> str:
    if isinstance(error.message, dict):
        message = error.message.get("message") or error.message.get("detail")
        return str(message or error.message)
    return str(error.message)


def _render_consent_history(events: list[dict]):
    if not events:
        st.caption("No consent changes have been recorded for this resume.")
        return

    for event in events:
        action = (
            "Recruiter search consent granted"
            if event["event_type"] == "granted"
            else "Recruiter search consent revoked"
        )
        occurred = (event.get("occurred_at") or "").replace("T", " ")
        with st.container(border=True):
            st.write(f"**{action}**")
            st.caption(
                f"Purpose: {event['purpose']} · Policy: {event['policy_version']}"
                + (f" · {occurred}" if occurred else "")
            )


def my_resumes():
    """Manage saved candidate resumes and their recruiter-search consent."""
    draft_generation_key = "_my_resume_draft_generation"
    draft_generation = st.session_state.get(draft_generation_key, 0)
    if st.session_state.pop("_my_resume_clear_draft", False):
        st.session_state["my_resume_draft_category"] = "General"
        st.session_state["my_resume_draft_other_category"] = ""
        st.session_state["my_resume_draft_text"] = ""
        st.session_state.pop(f"my_resume_upload_{draft_generation}", None)
        st.session_state.pop("my_resume_upload", None)
        st.session_state.pop("_my_resume_parsed_file_id", None)
        draft_generation += 1
        st.session_state[draft_generation_key] = draft_generation

    render_hero(
        "YOUR RESUMES AND PRIVACY",
        "My Resumes",
        "Save resumes privately, choose whether recruiters can find them, "
        "and review your consent history.",
        ["Private by default", "Consent you control", "History available"],
    )

    try:
        with st.spinner("Loading your resumes..."):
            resumes = api_client.list_resumes()
        resumes_loaded = True
    except ApiError as error:
        resumes = []
        resumes_loaded = False
        st.error(_api_error_text(error))

    try:
        with st.spinner("Loading the current privacy policy..."):
            policy = api_client.get_resume_consent_policy()
    except ApiError as error:
        policy = None
        st.error(
            "The current consent policy could not be loaded. "
            f"{_api_error_text(error)}"
        )

    if policy:
        with st.container(border=True):
            st.markdown("### Recruiter search privacy")
            st.caption(
                f"Purpose: {policy['purpose']} · Policy version: "
                f"{policy['policy_version']}"
            )
            st.info(policy["notice"])
    else:
        st.warning("Consent cannot be granted until the current policy is available.")

    st.markdown("## Saved resumes")
    if resumes_loaded and not resumes:
        st.info("You have no saved resumes yet. Add one below when you're ready.")
    elif resumes_loaded:
        searchable = sum(bool(resume.get("search_enabled")) for resume in resumes)
        private = len(resumes) - searchable
        total_col, private_col, searchable_col = st.columns(3, gap="medium")
        metric_card(total_col, "SAVED RESUMES", len(resumes))
        metric_card(private_col, "PRIVATE", private)
        metric_card(searchable_col, "SEARCHABLE", searchable)

        policy_nonce = st.session_state.get("_my_resume_policy_nonce", 0)
        for resume in resumes:
            resume_id = resume["id"]
            history_key = f"_my_resume_history_{resume_id}"
            history_open_key = f"_my_resume_history_open_{resume_id}"
            delete_review_key = f"_my_resume_delete_review_{resume_id}"
            delete_nonce_key = f"_my_resume_delete_nonce_{resume_id}"

            with st.container(border=True):
                st.subheader(resume.get("category") or "Uncategorised resume")
                created = (resume.get("created_at") or "")[:10]
                st.caption(
                    f"Saved {created}" if created else "Saved date unavailable"
                )
                if resume.get("search_enabled"):
                    st.success("Searchable by recruiters")
                else:
                    st.info("Private · not searchable by recruiters")

                view_col, history_col = st.columns(2, gap="small")
                with view_col:
                    if st.button("View full text", key=f"resume_view_{resume_id}"):
                        try:
                            with st.spinner("Loading resume text..."):
                                details = api_client.get_resume(resume_id)
                            st.code(details["text"], language=None)
                        except ApiError as error:
                            st.error(_api_error_text(error))

                with history_col:
                    if st.button(
                        "View consent history", key=f"resume_history_{resume_id}"
                    ):
                        try:
                            with st.spinner("Loading consent history..."):
                                st.session_state[history_key] = (
                                    api_client.resume_consent_events(resume_id)
                                )
                            st.session_state[history_open_key] = True
                            st.rerun()
                        except ApiError as error:
                            st.error(_api_error_text(error))

                if st.session_state.get(history_open_key):
                    st.markdown("#### Consent history")
                    _render_consent_history(st.session_state.get(history_key, []))

                if resume.get("search_enabled"):
                    st.markdown("#### Revoke recruiter search")
                    st.caption(
                        "Revocation blocks new searches and detail requests. "
                        "Requests authorized before revocation may finish."
                    )
                    revoke_confirmed = st.checkbox(
                        "I confirm that I want to revoke recruiter search consent.",
                        key=f"resume_revoke_confirm_{resume_id}",
                    )
                    if st.button(
                        "Revoke consent",
                        key=f"resume_revoke_{resume_id}",
                        disabled=not revoke_confirmed,
                    ):
                        try:
                            with st.spinner("Revoking consent..."):
                                api_client.revoke_resume_consent(resume_id)
                            st.session_state.pop(history_key, None)
                            st.session_state.pop(history_open_key, None)
                            flash(
                                "Recruiter search consent revoked. Future requests "
                                "will be blocked; already-authorized requests may finish.",
                                "success",
                            )
                            st.rerun()
                        except ApiError as error:
                            st.error(_api_error_text(error))
                elif policy:
                    st.markdown("#### Allow recruiter search")
                    st.caption(
                        "This resume remains private unless you grant consent below."
                    )
                    grant_confirmed = st.checkbox(
                        "I have read the policy above and explicitly agree to "
                        "recruiter search for this resume.",
                        key=(
                            f"resume_grant_confirm_{resume_id}_"
                            f"{policy['policy_version']}_{policy_nonce}"
                        ),
                    )
                    if st.button(
                        "Grant recruiter search",
                        key=f"resume_grant_{resume_id}",
                        type="primary",
                        disabled=not grant_confirmed,
                    ):
                        try:
                            with st.spinner("Recording your consent..."):
                                api_client.grant_resume_consent(
                                    resume_id,
                                    policy["policy_version"],
                                    confirmed=grant_confirmed,
                                )
                            st.session_state.pop(history_key, None)
                            st.session_state.pop(history_open_key, None)
                            flash("Recruiter search consent granted.", "success")
                            st.rerun()
                        except ApiError as error:
                            if error.status == 409:
                                st.session_state["_my_resume_policy_nonce"] = (
                                    policy_nonce + 1
                                )
                                try:
                                    with st.spinner(
                                        "Refreshing the consent policy..."
                                    ):
                                        api_client.get_resume_consent_policy()
                                    flash(
                                        "The consent policy changed. Review the "
                                        "updated notice and confirm again.",
                                        "warning",
                                    )
                                except ApiError as policy_error:
                                    flash(
                                        "The consent policy changed, but could not "
                                        "be refreshed. Try again before consenting. "
                                        + _api_error_text(policy_error),
                                        "error",
                                    )
                                st.rerun()
                            else:
                                st.error(_api_error_text(error))

                st.markdown("#### Deactivate resume")
                if not st.session_state.get(delete_review_key):
                    if st.button(
                        "Review history before deactivation",
                        key=f"resume_delete_review_{resume_id}",
                    ):
                        try:
                            with st.spinner("Loading history before deactivation..."):
                                st.session_state[history_key] = (
                                    api_client.resume_consent_events(resume_id)
                                )
                            st.session_state[delete_review_key] = True
                            st.rerun()
                        except ApiError as error:
                            st.error(_api_error_text(error))
                else:
                    st.warning(
                        "This deactivates the resume, removes it from active lists, "
                        "and disables recruiter search. Required consent and access "
                        "audit metadata will be retained."
                    )
                    st.markdown("#### Consent history retained with this resume")
                    _render_consent_history(st.session_state.get(history_key, []))
                    delete_nonce = st.session_state.get(delete_nonce_key, 0)
                    delete_confirmed = st.checkbox(
                        "I understand this resume will be deactivated and its audit metadata retained.",
                        key=f"resume_delete_confirm_{resume_id}_{delete_nonce}",
                    )
                    delete_col, cancel_col = st.columns(2, gap="small")
                    with delete_col:
                        if st.button(
                            "Deactivate resume",
                            key=f"resume_delete_{resume_id}",
                            disabled=not delete_confirmed,
                        ):
                            try:
                                with st.spinner("Deactivating resume..."):
                                    api_client.delete_resume(resume_id)
                                st.session_state.pop(history_key, None)
                                st.session_state.pop(history_open_key, None)
                                st.session_state.pop(delete_review_key, None)
                                flash(
                                    "Resume deactivated. Required audit metadata is retained.",
                                    "success",
                                )
                                st.rerun()
                            except ApiError as error:
                                st.error(_api_error_text(error))
                    with cancel_col:
                        if st.button(
                            "Cancel deactivation",
                            key=f"resume_delete_cancel_{resume_id}",
                        ):
                            st.session_state[delete_review_key] = False
                            st.session_state[delete_nonce_key] = delete_nonce + 1
                            st.rerun()

    st.divider()
    st.markdown("## Add a resume")
    with st.container(border=True):
        st.caption(
            "Choosing a file does not parse or save it. Extracting text sends it "
            "for parsing; only Save Resume stores the text in your account."
        )
        selected_category = st.selectbox(
            "Resume category",
            RESUME_CATEGORIES,
            key="my_resume_draft_category",
        )
        if selected_category == "Other":
            category = st.text_input(
                "Enter a category",
                key="my_resume_draft_other_category",
                max_chars=100,
            )
        else:
            category = selected_category

        uploaded = st.file_uploader(
            "Upload a resume to extract text (PDF, DOCX or TXT)",
            type=["pdf", "docx", "txt"],
            key=f"my_resume_upload_{draft_generation}",
            max_upload_size=MAX_RESUME_UPLOAD_MB,
        )
        if st.button(
            "Extract Text",
            key="my_resume_extract",
            disabled=uploaded is None,
        ):
            try:
                with st.spinner("Extracting text..."):
                    extracted = api_client.parse_resume(
                        uploaded.name, uploaded.getvalue()
                    )
                st.session_state["my_resume_draft_text"] = extracted["text"]
                st.session_state["_my_resume_parsed_file_id"] = uploaded.file_id
                st.success(
                    f"Extracted {extracted['characters']:,} characters. "
                    "Review and edit below."
                )
            except ApiError as error:
                st.error(_api_error_text(error))

        resume_text = st.text_area(
            "Resume text",
            height=250,
            key="my_resume_draft_text",
            placeholder="Paste resume text here, or select a file and choose Extract Text.",
        )
        st.caption(
            "New resumes are private by default. Saving does not grant "
            "recruiter search consent."
        )
        if st.button(
            "Save Resume",
            key="my_resume_save",
            type="primary",
        ):
            if not category.strip():
                st.warning("Enter a category before saving.")
            elif not resume_text.strip():
                st.warning("Add or extract resume text before saving.")
            else:
                try:
                    with st.spinner("Saving resume privately..."):
                        api_client.create_resume(category.strip(), resume_text)
                    st.session_state["_my_resume_clear_draft"] = True
                    flash(
                        "Resume saved privately. Recruiter search remains off "
                        "until you grant consent.",
                        "success",
                    )
                    st.rerun()
                except ApiError as error:
                    st.error(_api_error_text(error))
