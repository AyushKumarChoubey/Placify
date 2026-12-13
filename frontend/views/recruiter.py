import html

import streamlit as st

import api_client
from api_client import ApiError
from components import (
    flash, metric_card, nav_button, pager, render_chips, render_hero,
    reset_page_on_change, short_text,
)

JOB_TYPES = ["Full-time", "Internship", "Part-time", "Contract", "Remote"]
STATUSES = ["Applied", "Under review", "Interview", "Rejected", "Offer"]


def _render_resume_preview(text: str, limit: int = 6000) -> None:
    """Render resume text with explicit contrast, wrapping, and HTML escaping."""
    safe_text = html.escape(short_text(text, limit))
    st.markdown(
        f'<div class="resume-preview">{safe_text}</div>',
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------
# DASHBOARD
# ---------------------------------------------------------

def dashboard():
    render_hero(
        "THE RECRUITER WORKSPACE",
        "Meet your next great candidate.",
        "Publish opportunities, review applicants and search the "
        "resume dataset.",
        ["Publish jobs", "Discover candidates", "Manage listings"],
    )

    try:
        stats = api_client.recruiter_stats()
        jobs = api_client.my_jobs()
    except ApiError as error:
        st.error(error.message)
        return

    c1, c2, c3 = st.columns(3, gap="large")
    metric_card(c1, "YOUR LISTINGS", stats["listings"])
    metric_card(c2, "APPLICATIONS RECEIVED", stats["applications"])
    metric_card(c3, "SEARCHABLE RESUMES", f"{stats['searchable_resumes']:,}")

    st.write("")
    left, right = st.columns(2, gap="large")

    with left:
        with st.container(border=True):
            st.markdown("### 📢 Publish a job")
            st.write("Create a role that job seekers can find and apply to.")
            nav_button("Create a listing", "Post a Job", "dash_post")

    with right:
        with st.container(border=True):
            st.markdown("### 👥 Discover candidates")
            st.write("Search resumes available in the dataset.")
            nav_button("Browse candidates", "Find Candidates", "dash_find")

    st.markdown("## Recent listings")

    if not jobs:
        st.info("Your listings will appear here after you create one.")
    else:
        for job in jobs[:5]:
            with st.container(border=True):
                st.markdown(f"### {job['title']}")
                st.write(f"{job['company']} · {job['location']}")
                st.caption(f"Required skills: {job['skills']}")


# ---------------------------------------------------------
# POST A JOB
# ---------------------------------------------------------

def post_job():
    render_hero(
        "HIRING STARTS HERE",
        "Create your next opportunity.",
        "Add the details candidates need to understand your opening.",
        ["Create a listing", "Specify requirements", "Discover talent"],
    )

    try:
        default_company = api_client.get_recruiter_profile()["company"]
    except ApiError:
        default_company = ""

    with st.container(border=True):
        st.markdown("### Job details")

        with st.form("create_job_form"):
            title = st.text_input("Job title *")
            company = st.text_input("Company name *", value=default_company)
            location = st.text_input("Location *")
            job_type = st.selectbox("Employment type", JOB_TYPES)
            skills = st.text_input(
                "Required skills *", placeholder="Python, SQL, Git"
            )
            description = st.text_area("Job description *", height=180)

            submitted = st.form_submit_button(
                "✦ Publish listing", type="primary",
                width="stretch",
            )

        if submitted:
            if not all(
                [title.strip(), company.strip(), location.strip(),
                 skills.strip(), description.strip()]
            ):
                st.error("Please complete all required fields.")
            else:
                try:
                    api_client.create_job({
                        "title": title.strip(),
                        "company": company.strip(),
                        "location": location.strip(),
                        "job_type": job_type,
                        "skills": skills.strip(),
                        "description": description.strip(),
                    })
                    st.success(
                        "Listing published. Job seekers can now find it. "
                        "Manage it under Manage Listings."
                    )
                except ApiError as error:
                    st.error(error.message)


# ---------------------------------------------------------
# FIND CANDIDATES
# ---------------------------------------------------------

def find_candidates():
    render_hero(
        "TALENT DISCOVERY",
        "Find skills that fit your team.",
        "Search candidate resumes only when their owners enabled search, or "
        "browse the separate demo dataset.",
        ["Resume search", "Category filters", "Skill discovery"],
    )

    collection = st.selectbox(
        "Resume collection", ["Consented candidates", "Demo dataset"]
    )
    demo_mode = collection == "Demo dataset"
    categories_fn = (
        api_client.demo_candidate_categories
        if demo_mode else api_client.candidate_categories
    )
    search_fn = api_client.demo_candidates if demo_mode else api_client.candidates
    detail_fn = (
        api_client.demo_candidate_detail if demo_mode else api_client.candidate_detail
    )

    try:
        categories = ["All categories"] + categories_fn()
    except ApiError as error:
        st.error(error.message)
        return

    c1, c2 = st.columns([3, 2], gap="medium")
    query = c1.text_input(
        "Search candidates", placeholder="e.g. Python, Java, HR, Developer"
    )
    category = c2.selectbox("Resume category", categories)

    query = query.strip()
    limit = 20
    page_no = reset_page_on_change("cand_page", (query, category))

    try:
        data = search_fn(query, category, page_no, limit)
    except ApiError as error:
        st.error(error.message)
        return

    collection_label = "demo resume record(s)" if demo_mode else "candidate resume(s)"
    st.caption(f"{data['total']:,} {collection_label} match your filters.")

    if demo_mode:
        st.info("Demo resumes are isolated from candidate resumes and do not represent consent.")

    for candidate in data["items"]:
        with st.container(border=True):
            st.markdown(f"### Resume record {candidate['id']}")
            st.caption(f"Category: {candidate['category']}")
            st.markdown("**Detected keywords**")
            render_chips(candidate["skills"])

            with st.expander("Preview resume text"):
                _render_resume_preview(candidate["snippet"], limit=6000)

                if st.checkbox(
                    "Load full resume", key=f"full_{candidate['id']}"
                ):
                    try:
                        detail = detail_fn(candidate["id"])
                        resume_text = (
                            detail.get("text") if isinstance(detail, dict) else None
                        )
                        if not isinstance(resume_text, str) or not resume_text.strip():
                            st.warning("Full resume text is unavailable for this record.")
                        else:
                            _render_resume_preview(resume_text)
                    except ApiError as error:
                        st.error(error.message)

    if data["total"] > limit:
        pager("cand_page", data["total"], limit)

    if not demo_mode:
        st.caption("Only active candidate resumes with search consent are returned.")


# ---------------------------------------------------------
# MANAGE LISTINGS (with applicants)
# ---------------------------------------------------------

def _applicants_panel(job_id: int):
    try:
        rows = api_client.applicants(job_id)
    except ApiError as error:
        st.error(error.message)
        return

    if not rows:
        st.caption("No applicants yet.")
        return

    for applicant in rows:
        with st.container(border=True):
            st.markdown(f"**{applicant['name'] or applicant['email']}**")
            applied = (applicant.get("applied_at") or "")[:10]
            st.caption(
                f"{applicant['email']}"
                + (f" · applied {applied}" if applied else "")
            )
            if applicant["headline"]:
                st.write(applicant["headline"])
            if applicant["skills"]:
                st.caption(f"Skills: {short_text(applicant['skills'], 250)}")

            if applicant["status"] not in STATUSES:
                st.caption(f"Status: {applicant['status']}")
                continue

            c1, c2 = st.columns([3, 1], gap="medium")
            new_status = c1.selectbox(
                "Status", STATUSES,
                index=STATUSES.index(applicant["status"]),
                key=f"status_{applicant['application_id']}",
            )
            c2.write("")
            c2.write("")
            if c2.button(
                "Save", key=f"save_status_{applicant['application_id']}",
                width="stretch",
            ):
                try:
                    api_client.update_application(
                        applicant["application_id"], new_status
                    )
                    flash("Applicant status updated.")
                except ApiError as error:
                    flash(error.message, "error")
                st.rerun()


def manage_listings():
    render_hero(
        "YOUR OPEN ROLES",
        "Manage your job listings.",
        "Review applicants, update their status, or remove a listing.",
        ["Review listings", "Manage hiring", "Keep roles organised"],
    )

    try:
        jobs = api_client.my_jobs()
    except ApiError as error:
        st.error(error.message)
        return

    if not jobs:
        st.info("You haven't created any listings yet.")
        return

    for job in jobs:
        with st.container(border=True):
            st.markdown(f"### {job['title']}")
            st.write(f"{job['company']} · {job['location']}")
            st.caption(
                f"{job.get('job_type') or ''} · "
                f"Required skills: {job['skills']}"
            )
            st.write(short_text(job["description"], 600))

            if st.checkbox("Show applicants", key=f"show_apps_{job['id']}"):
                _applicants_panel(job["id"])

            if st.button("Remove listing", key=f"remove_{job['id']}"):
                try:
                    api_client.delete_job(job["id"])
                    flash("Listing and its applications removed.", "info")
                except ApiError as error:
                    flash(error.message, "error")
                st.rerun()


# ---------------------------------------------------------
# RECRUITER PROFILE
# ---------------------------------------------------------

def recruiter_profile():
    render_hero(
        "RECRUITER ACCOUNT",
        "Set up your company profile.",
        "Add the details you want associated with your hiring workspace.",
        ["Company details", "Contact information", "Organisation profile"],
    )

    try:
        profile = api_client.get_recruiter_profile()
    except ApiError as error:
        st.error(error.message)
        return

    with st.form("recruiter_profile_form"):
        company = st.text_input(
            "Company / organisation", value=profile["company"]
        )
        contact = st.text_input("Contact person", value=profile["contact"])
        st.text_input(
            "Work email", value=st.session_state.get("email", ""),
            disabled=True,
        )
        website = st.text_input("Company website", value=profile["website"])

        saved = st.form_submit_button(
            "Save company profile", type="primary", width="stretch"
        )

    if saved:
        try:
            api_client.save_recruiter_profile({
                "company": company, "contact": contact, "website": website,
            })
            st.success("Company profile saved.")
        except ApiError as error:
            st.error(error.message)
