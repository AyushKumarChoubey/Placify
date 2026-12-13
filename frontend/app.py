import time

import streamlit as st

# Must be the first Streamlit command
st.set_page_config(
    page_title="Placify | Your Career Platform",
    page_icon="✦",
    layout="wide",
    initial_sidebar_state="expanded",
)

import api_client
from components import show_flash
from styles import inject_css
from views import auth, recruiter, seeker

inject_css()

SEEKER_PAGES = {
    "Home": seeker.home,
    "My Resumes": seeker.my_resumes,
    "Resume Analyser": seeker.resume_analyser,
    "Find Jobs": seeker.find_jobs,
    "My Applications": seeker.my_applications,
    "My Profile": seeker.my_profile,
}

RECRUITER_PAGES = {
    "Recruiter Dashboard": recruiter.dashboard,
    "Post a Job": recruiter.post_job,
    "Find Candidates": recruiter.find_candidates,
    "Manage Listings": recruiter.manage_listings,
    "Recruiter Profile": recruiter.recruiter_profile,
}

# ---------- restore a saved login (after a browser refresh) ----------

api_client.restore_session()

# ---------- login gate ----------

if not api_client.is_logged_in():
    auth.render()
    st.stop()

role = st.session_state["role"]
pages = SEEKER_PAGES if role == "seeker" else RECRUITER_PAGES

# go_to() in components.py reads this to know which radio to change
nav_key = f"nav_{role}"
st.session_state["nav_key"] = nav_key

# ---------- sidebar ----------

with st.sidebar:
    st.markdown(
        '<div class="brand">Plac<span>ify</span></div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        '<div class="sidebar-note">Find your fit. Build your future.</div>',
        unsafe_allow_html=True,
    )

    st.caption(st.session_state.get("email", ""))
    st.caption("Job Seeker" if role == "seeker" else "Recruiter")

    st.divider()
    page = st.radio("WORKSPACE", list(pages), key=nav_key)
    st.divider()

    if st.button("Log out", width="stretch"):
        api_client.logout()
        time.sleep(0.6)  # let the cookie deletion finish
        st.rerun()

# ---------- page ----------

show_flash()
pages[page]()

st.divider()
st.markdown(
    '<div class="footer">Placify · Your Career, Your Next Opportunity</div>',
    unsafe_allow_html=True,
)
