import html
from datetime import datetime

import streamlit as st

import api_client
from api_client import ApiError
from components import (
    flash, metric_card, nav_button, pager, render_chips, render_hero,
    reset_page_on_change, short_text,
)

JOB_TYPES = ["Full-time", "Internship", "Part-time", "Contract", "Remote"]
STATUSES = ["Applied", "Under review", "Interview", "Rejected", "Offer"]
APPLICATION_FILTERS = ["All statuses", *STATUSES, "Withdrawn"]


def _status_options(current: str) -> list[str]:
    transitions = {
        "Applied": ["Under review", "Rejected"],
        "Under review": ["Interview", "Offer", "Rejected"],
        "Interview": ["Offer", "Rejected"],
        "Offer": [],
        "Rejected": [],
        "Withdrawn": [],
    }
    return [current, *transitions.get(current, [])]


def _render_status_history(events: list[dict], *, empty_label: str) -> None:
    if not events:
        st.caption(empty_label)
        return
    for event in events:
        when = (event.get("occurred_at") or "")[:16].replace("T", " ")
        transition = (
            f"{event['from_status']} → {event['to_status']}"
            if event.get("from_status")
            else f"Application submitted · {event['to_status']}"
        )
        actor = event.get("actor_role", "")
        st.caption(" · ".join(part for part in (transition, actor, when) if part))


def _clear_candidate_search():
    st.session_state["cand_query"] = ""
    st.session_state["cand_category"] = "All categories"
    st.session_state["cand_skills"] = ""
    st.session_state["cand_skill_match"] = "all"
    st.session_state["cand_sort"] = "relevance"
    st.session_state["cand_page"] = 1


def _close_candidate_profile(profile_key: str, full_key: str) -> None:
    st.session_state[profile_key] = False
    st.session_state[full_key] = False


def _clear_candidate_profiles() -> None:
    for key in list(st.session_state.keys()):
        if key.startswith("candidate_profile_open_"):
            st.session_state[key] = False
            suffix = key.removeprefix("candidate_profile_open_")
            st.session_state[f"full_{suffix}"] = False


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
        "Your hiring, at a glance.",
        "Track your listings and applications, then continue managing "
        "your hiring activity.",
        ["Publish jobs", "Discover candidates", "Manage listings"],
    )

    stats = None
    jobs = None
    stats_error = None
    jobs_error = None
    with st.spinner("Loading your recruiter dashboard..."):
        try:
            stats = api_client.recruiter_stats()
        except ApiError as error:
            stats_error = error

        try:
            jobs = api_client.my_jobs()
        except ApiError as error:
            jobs_error = error

    if stats_error:
        st.warning(f"Dashboard metrics are unavailable: {stats_error.message}")
    elif stats is not None:
        c1, c2, c3 = st.columns(3, gap="large")
        metric_card(c1, "YOUR JOB LISTINGS", stats.get("listings", "—"))
        metric_card(
            c2,
            "APPLICATIONS TO YOUR LISTINGS",
            stats.get("applications", "—"),
        )
        metric_card(
            c3,
            "SEARCHABLE RESUMES ACROSS PLACIFY",
            f"{stats['searchable_resumes']:,}"
            if isinstance(stats.get("searchable_resumes"), int)
            else "—",
        )
        with c3:
            st.caption("Active resumes whose owners currently allow recruiter search.")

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

    st.divider()
    listings_header, listings_action = st.columns([3, 1], gap="medium")
    listings_header.markdown("## Recent job listings")
    with listings_action:
        nav_button("Manage all listings", "Manage Listings", "dash_manage_listings")

    if jobs_error:
        st.warning(f"Your job listings are unavailable: {jobs_error.message}")
    elif not jobs:
        with st.container(border=True):
            st.info("You have no job listings yet. Create one to start hiring.")
            nav_button("Create your first listing", "Post a Job", "dash_first_job")
    else:
        for job in jobs[:5]:
            with st.container(border=True):
                st.subheader(job.get("title") or "Untitled listing")
                company_location = [
                    value for value in (job.get("company"), job.get("location"))
                    if value
                ]
                if company_location:
                    st.write(" · ".join(company_location))

                details = []
                status = job.get("status")
                if not status and job.get("source") == "posted":
                    status = "Published"
                if status:
                    details.append(f"Status: {status}")

                created_at = job.get("created_at")
                if isinstance(created_at, str):
                    try:
                        created_at = datetime.fromisoformat(
                            created_at.replace("Z", "+00:00")
                        )
                    except ValueError:
                        created_at = None
                if isinstance(created_at, datetime):
                    details.append(f"Created {created_at.strftime('%b %d, %Y')}")

                if details:
                    st.caption(" · ".join(details))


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
            status_choice = st.selectbox(
                "Listing visibility",
                ["Publish now", "Save as draft"],
                help="Draft listings are private to you until published.",
            )

            submitted = st.form_submit_button(
                "✦ Save listing", type="primary",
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
                        "status": "Published" if status_choice == "Publish now" else "Draft",
                    })
                    st.success(
                        "Listing published and visible to job seekers."
                        if status_choice == "Publish now"
                        else "Draft saved privately. Publish it from Manage Listings when ready."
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
        "Resume collection",
        ["Consented candidates", "Demo dataset"],
        key="cand_collection",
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
        with st.spinner("Loading resume categories..."):
            categories = ["All categories"] + categories_fn()
    except ApiError as error:
        _clear_candidate_profiles()
        st.error(error.message)
        return

    c1, c2 = st.columns([3, 2], gap="medium")
    query = c1.text_input(
        "Keywords or phrase",
        placeholder="e.g. backend developer, data analysis",
        key="cand_query",
    )
    category = c2.selectbox(
        "Resume category", categories, key="cand_category"
    )

    skill_col, match_col, sort_col = st.columns([3, 2, 2], gap="medium")
    skill_input = skill_col.text_input(
        "Skills",
        placeholder="Python, SQL",
        help="Enter up to 10 skill names separated by commas.",
        key="cand_skills",
    )
    skill_match = match_col.selectbox(
        "Skill matching",
        options=["all", "any"],
        format_func=lambda value: (
            "All selected skills (AND)" if value == "all"
            else "Any selected skill (OR)"
        ),
        key="cand_skill_match",
    )
    sort = sort_col.selectbox(
        "Sort results",
        options=["relevance", "newest"],
        format_func=lambda value: (
            "Most relevant" if value == "relevance" else "Newest first"
        ),
        key="cand_sort",
    )

    st.button(
        "Clear filters",
        key="clear_candidate_filters",
        on_click=_clear_candidate_search,
    )

    query = query.strip()
    skill_terms = []
    seen_skills = set()
    for term in skill_input.split(","):
        clean_term = term.strip()
        normalised = clean_term.casefold()
        if clean_term and normalised not in seen_skills:
            skill_terms.append(clean_term)
            seen_skills.add(normalised)

    limit = 20
    page_no = reset_page_on_change(
        "cand_page",
        (
            collection,
            query,
            category,
            tuple(skill.casefold() for skill in skill_terms),
            skill_match,
            sort,
        ),
    )

    try:
        progress_label = (
            "Searching demo resumes..." if demo_mode
            else "Searching active candidate resumes..."
        )
        with st.spinner(progress_label):
            data = search_fn(
                q=query,
                category=category,
                page=page_no,
                limit=limit,
                skills=skill_terms,
                skill_match=skill_match,
                sort=sort,
            )
    except ApiError as error:
        _clear_candidate_profiles()
        st.error(error.message)
        return

    collection_label = "demo resume(s)" if demo_mode else "candidate resume(s)"
    active_filters = []
    if query:
        active_filters.append(f"Keywords: {query}")
    if category != "All categories":
        active_filters.append(f"Category: {category}")
    if skill_terms:
        mode_label = "AND" if skill_match == "all" else "OR"
        active_filters.append(f"Skills ({mode_label}): {', '.join(skill_terms)}")
    sort_label = "relevance" if sort == "relevance" else "newest first"
    filter_summary = (
        " · ".join(active_filters) if active_filters else "No filters applied"
    )
    st.caption(
        f"{data['total']:,} {collection_label} match. "
        f"{filter_summary} · Sorted by {sort_label}."
    )

    if demo_mode:
        st.info("Demo resumes are isolated from candidate resumes and do not represent consent.")

    profile_scope = "demo" if demo_mode else "candidate"
    previous_scope = st.session_state.get("_candidate_profile_scope")
    if previous_scope and previous_scope != profile_scope:
        _clear_candidate_profiles()
    st.session_state["_candidate_profile_scope"] = profile_scope
    visible_ids = {int(candidate["id"]) for candidate in data["items"]}
    # Clear profile/open-text controls when a result leaves the current
    # collection or page, including after consent revocation.
    for state_key in list(st.session_state.keys()):
        prefix = f"candidate_profile_open_{profile_scope}_"
        if state_key.startswith(prefix):
            try:
                stored_id = int(state_key[len(prefix):])
            except ValueError:
                continue
            if stored_id not in visible_ids:
                st.session_state[state_key] = False
                st.session_state[f"full_{profile_scope}_{stored_id}"] = False

    if not data["items"]:
        st.info(
            "No resumes matched these filters. Adjust your search or clear "
            "filters to see more results."
        )
    else:
        for candidate in data["items"]:
            with st.container(border=True):
                st.markdown(f"### Anonymous candidate profile · Resume {candidate['id']}")
                st.caption("Profile identity and contact details are not included in resume search.")
                st.caption(f"Category: {candidate['category']}")
                st.markdown("**Detected keywords**")
                render_chips(candidate["skills"])

                candidate_id = candidate["id"]
                profile_key = f"candidate_profile_open_{profile_scope}_{candidate_id}"
                full_key = f"full_{profile_scope}_{candidate_id}"
                if st.button(
                    "Open anonymous profile",
                    key=f"open_profile_{profile_scope}_{candidate_id}",
                ):
                    st.session_state[profile_key] = True

                if st.session_state.get(profile_key, False):
                    st.markdown("#### Resume-derived profile")
                    st.caption(
                        "Only consented resume content is available here. "
                        "Identity and contact details are not shown."
                    )
                    st.caption(
                        "Resume text is retrieved only after you choose to load it."
                    )

                    if st.checkbox(
                        "Load full resume", key=full_key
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

                    st.button(
                        "Close profile",
                        key=f"close_profile_{profile_scope}_{candidate_id}",
                        on_click=_close_candidate_profile,
                        args=(profile_key, full_key),
                    )

    if data["total"] > limit:
        pager("cand_page", data["total"], limit)

    if not demo_mode:
        st.caption("Only active candidate resumes with search consent are returned.")


# ---------------------------------------------------------
# MANAGE LISTINGS (with applicants)
# ---------------------------------------------------------

def _applicants_panel(job_id: int):
    filter_key = f"applicant_filter_{job_id}"
    selected_status = st.selectbox(
        "Application status",
        APPLICATION_FILTERS,
        key=filter_key,
    )
    status_filter = None if selected_status == "All statuses" else selected_status
    page_key = f"applicants_page_{job_id}"
    page_no = reset_page_on_change(page_key, (job_id, status_filter))
    try:
        data = api_client.applicants(
            job_id, status=status_filter, page=page_no, limit=20
        )
    except ApiError as error:
        st.error(error.message)
        return

    rows = data.get("items", []) if isinstance(data, dict) else data
    if isinstance(data, dict):
        st.caption(
            f"{data.get('total', len(rows))} applicant(s) match this view. "
            + " · ".join(
                f"{name}: {count}"
                for name, count in data.get("status_counts", {}).items()
                if count
            )
        )

    if not rows:
        st.caption(
            "No applicants match this status filter."
            if status_filter else "No applicants yet."
        )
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

            c1, c2 = st.columns([3, 1], gap="medium")
            status_options = _status_options(applicant["status"])
            new_status = c1.selectbox(
                "Status", status_options,
                index=0,
                key=f"status_{applicant['application_id']}",
                disabled=len(status_options) == 1,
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

            with st.expander("Application status history"):
                _render_status_history(
                    applicant.get("status_history", []),
                    empty_label="No history was recorded before status tracking was introduced.",
                )

    if isinstance(data, dict) and data.get("total", 0) > data.get("limit", 20):
        pager(page_key, data["total"], data["limit"])


def _job_matches_panel(job: dict):
    job_id = job["id"]
    st.markdown("#### Candidate matching")
    st.caption(
        "Searches only active real resumes with current recruiter-search consent. "
        "Coverage reflects explicit text mentions; it is not a hiring probability."
    )
    if not st.checkbox(
        "Show currently consented matches",
        key=f"show_job_matches_{job_id}",
    ):
        return

    page_key = f"job_match_page_{job_id}"
    page_no = reset_page_on_change(page_key, (job_id,))
    limit = 20
    try:
        with st.spinner("Checking current consent and matching resumes..."):
            data = api_client.job_candidate_matches(job_id, page=page_no, limit=limit)
    except ApiError as error:
        st.error(error.message)
        return

    st.caption(
        f"{data['total']:,} active, consented resume(s) · "
        f"Page {data['page']} · Ranked by required skill coverage, preferred "
        "skill coverage, then lexical text similarity."
    )
    if not data["items"]:
        st.info("No currently consented resumes are available for this listing.")
        return

    for match in data["items"]:
        with st.container(border=True):
            st.markdown(f"**Anonymous resume {match['id']}** · {match['category']}")
            coverage = (
                f"Required skill coverage: {match['required_skill_coverage']}%"
                if match.get("required_skill_coverage") is not None
                else "No structured required skills identified"
            )
            if match.get("preferred_skill_coverage") is not None:
                coverage += f" · Preferred: {match['preferred_skill_coverage']}%"
            st.caption(coverage)
            if match.get("matched_required_skills"):
                st.markdown("**Required skills mentioned**")
                render_chips(match["matched_required_skills"])
            if match.get("missing_required_skills"):
                st.markdown("**Required skills not found in the text**")
                render_chips(match["missing_required_skills"], "gap-chip")
            if match.get("matched_preferred_skills"):
                st.markdown("**Preferred skills mentioned**")
                render_chips(match["matched_preferred_skills"])
            if match.get("missing_preferred_skills"):
                st.markdown("**Preferred skills not found in the text**")
                render_chips(match["missing_preferred_skills"], "gap-chip")

            exp_status = match.get("experience_status", "not_required")
            if exp_status == "not_stated":
                st.caption("Experience requirement: the resume does not state years of experience.")
            elif exp_status == "meets":
                st.caption(
                    f"Resume states {match.get('candidate_experience_years'):g} years; "
                    f"listing states {match.get('required_experience_years'):g} required."
                )
            elif exp_status == "below":
                st.caption(
                    f"Resume states {match.get('candidate_experience_years'):g} years; "
                    f"listing states {match.get('required_experience_years'):g} required."
                )
            elif exp_status == "not_required":
                st.caption("No explicit years-of-experience requirement was identified.")
            if match.get("required_education_level"):
                st.caption(
                    (
                        "No degree level was stated in the labelled education section. "
                        if match.get("education_status") == "not_stated"
                        else (
                            f"The labelled education section mentions "
                            f"{match.get('candidate_education_level')}; completion is not verified. "
                        )
                    )
                    + f"Listing {match.get('education_requirement_type') or 'education'} level: "
                    f"{match.get('required_education_level')}."
                )

            profile_key = f"job_match_profile_{job_id}_{match['id']}"
            if st.checkbox("Open consented profile", key=profile_key):
                st.caption(
                    "Profile access checks current consent again. Resume text is "
                    "loaded only after you select it."
                )
                full_key = f"job_match_full_{job_id}_{match['id']}"
                if st.checkbox("Load full resume", key=full_key):
                    try:
                        detail = api_client.candidate_detail(match["id"])
                        resume_text = detail.get("text") if isinstance(detail, dict) else None
                        if isinstance(resume_text, str) and resume_text.strip():
                            _render_resume_preview(resume_text)
                        else:
                            st.warning("Full resume text is unavailable.")
                    except ApiError as error:
                        st.error(error.message)

    if data["total"] > limit:
        pager(page_key, data["total"], limit)


def manage_listings():
    render_hero(
        "YOUR OPEN ROLES",
        "Manage your job listings.",
        "Edit roles, publish or close listings, and track applicant decisions.",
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
                f"Status: {job.get('status', 'Published')} · {job.get('job_type') or ''} · "
                f"Required skills: {job['skills']}"
            )
            st.write(short_text(job["description"], 600))

            with st.expander("Edit listing details"):
                with st.form(f"edit_job_{job['id']}"):
                    title = st.text_input("Job title", value=job["title"])
                    company = st.text_input("Company", value=job["company"])
                    location = st.text_input("Location", value=job["location"])
                    job_type = st.selectbox(
                        "Employment type",
                        JOB_TYPES,
                        index=JOB_TYPES.index(job["job_type"])
                        if job.get("job_type") in JOB_TYPES else 0,
                    )
                    skills = st.text_input("Required skills", value=job["skills"])
                    description = st.text_area(
                        "Job description", value=job["description"], height=140
                    )
                    saved = st.form_submit_button("Save listing details")
                if saved:
                    if not all(value.strip() for value in (
                        title, company, location, skills, description
                    )):
                        st.error("Complete all listing fields before saving.")
                    else:
                        try:
                            api_client.update_job(job["id"], {
                                "title": title.strip(),
                                "company": company.strip(),
                                "location": location.strip(),
                                "job_type": job_type,
                                "skills": skills.strip(),
                                "description": description.strip(),
                            })
                            flash("Listing details saved.")
                        except ApiError as error:
                            flash(error.message, "error")
                        st.rerun()

            current_status = job.get("status", "Published")
            if current_status == "Published":
                if st.button("Close listing", key=f"close_job_{job['id']}"):
                    try:
                        api_client.update_job_status(job["id"], "Closed")
                        flash("Listing closed. Existing applications are preserved.", "info")
                    except ApiError as error:
                        flash(error.message, "error")
                    st.rerun()
            elif current_status == "Closed":
                if st.button("Reopen listing", key=f"reopen_job_{job['id']}"):
                    try:
                        api_client.update_job_status(job["id"], "Published")
                        flash("Listing reopened and visible to job seekers.", "info")
                    except ApiError as error:
                        flash(error.message, "error")
                    st.rerun()
            elif current_status == "Draft":
                if st.button("Publish draft", key=f"publish_job_{job['id']}"):
                    try:
                        api_client.update_job_status(job["id"], "Published")
                        flash("Draft published and visible to job seekers.", "info")
                    except ApiError as error:
                        flash(error.message, "error")
                    st.rerun()

            if st.checkbox("Show applicants", key=f"show_apps_{job['id']}"):
                _applicants_panel(job["id"])

            with st.expander("Match candidates to this job"):
                _job_matches_panel(job)

            if current_status in ("Draft", "Closed"):
                confirmed = st.checkbox(
                    "Confirm deletion of this listing",
                    key=f"confirm_delete_{job['id']}",
                )
                st.caption(
                    "Listings with applications cannot be deleted. Close a listing to stop new applications while preserving its history."
                )
                if st.button(
                    "Delete listing",
                    key=f"remove_{job['id']}",
                    disabled=not confirmed,
                ):
                    try:
                        api_client.delete_job(job["id"])
                        flash("Listing deleted.", "info")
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
