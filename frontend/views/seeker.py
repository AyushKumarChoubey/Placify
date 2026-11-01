import streamlit as st

import api_client
from api_client import ApiError
from components import (
    flash, metric_card, nav_button, pager, render_chips, render_hero,
    reset_page_on_change, short_text,
)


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

    if st.button("✦ Analyse Resume", type="primary", use_container_width=True):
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

        a, b, c, d = st.columns(4, gap="medium")
        metric_card(a, "KEYWORD MATCH", f"{analysis['score']}%")
        metric_card(b, "TEXT SIMILARITY", f"{analysis['similarity']}%")
        metric_card(c, "MATCHED SKILLS", len(analysis["matched"]))
        metric_card(d, "POTENTIAL GAPS", len(analysis["missing"]))

        st.progress(min(max(analysis["score"], 0), 100) / 100)

        left, right = st.columns(2, gap="large")
        with left:
            with st.container(border=True):
                st.markdown("### ✅ Matching skills")
                render_chips(analysis["matched"])
        with right:
            with st.container(border=True):
                st.markdown("### 🌱 Skills to develop")
                render_chips(analysis["missing"], "gap-chip")

        st.caption(
            "Keyword match is a simple skill-overlap percentage. Text "
            "similarity compares overall wording. Neither is a validated "
            "ATS score or a hiring recommendation."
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
                use_container_width=True,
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

            if application["status"] not in ("Withdrawn", "Rejected", "Offer"):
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
            "Save profile", type="primary", use_container_width=True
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