import streamlit as st

import api_client
from api_client import ApiError
from components import render_hero, show_flash

ROLES = {"Job Seeker": "seeker", "Recruiter": "recruiter"}


def render():
    _, centre, _ = st.columns([1, 2, 1])

    with centre:
        render_hero(
            "WELCOME TO PLACIFY",
            "Find your fit. Build your future.",
            "Log in or create an account to continue.",
            ["Resume insights", "Job discovery", "Hiring tools"],
        )
        show_flash()

        login_tab, register_tab = st.tabs(["Log in", "Create account"])

        with login_tab:
            with st.form("login_form"):
                email = st.text_input("Email address")
                password = st.text_input("Password", type="password")
                submitted = st.form_submit_button(
                    "Log in", type="primary", width="stretch"
                )

            if submitted:
                if not email.strip() or not password:
                    st.warning("Enter your email and password.")
                else:
                    try:
                        api_client.login(email, password)
                    except ApiError as error:
                        st.error(error.message)
                    else:
                        st.rerun()

        with register_tab:
            with st.form("register_form"):
                new_email = st.text_input("Email address", key="reg_email")
                role_label = st.selectbox("I am a", list(ROLES))
                new_password = st.text_input(
                    "Password (12+ characters)", type="password",
                    key="reg_password",
                )
                confirm = st.text_input(
                    "Confirm password", type="password", key="reg_confirm"
                )
                invite_code = st.text_input(
                    "Recruiter invitation code (required for recruiters)",
                    type="password",
                    help=(
                        "Recruiter accounts require a code supplied by the "
                        "Placify administrator. Job seekers can leave this blank."
                    ),
                )
                created = st.form_submit_button(
                    "Create account", type="primary", width="stretch"
                )

            if created:
                if not new_email.strip():
                    st.warning("Enter an email address.")
                elif len(new_password) < 12:
                    st.warning("Use a password of at least 12 characters.")
                elif len(new_password.encode("utf-8")) > 72:
                    st.warning("Your password must not exceed 72 UTF-8 bytes.")
                elif new_password != confirm:
                    st.warning("The two passwords do not match.")
                else:
                    try:
                        api_client.register(
                            new_email,
                            new_password,
                            ROLES[role_label],
                            recruiter_invite_code=invite_code.strip() or None,
                        )
                        api_client.login(new_email, new_password)
                    except ApiError as error:
                        st.error(error.message)
                    else:
                        st.rerun()
