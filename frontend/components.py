import html
import math

import streamlit as st


def short_text(value, limit: int = 500) -> str:
    value = "" if value is None else str(value).strip()
    return value if len(value) <= limit else value[:limit].rstrip() + "..."


def render_hero(eyebrow: str, title: str, description: str, tags: list):
    tags_html = "".join(
        f'<span class="hero-tag">{html.escape(tag)}</span>' for tag in tags
    )
    st.markdown(
        f"""
        <div class="hero">
            <div class="eyebrow">{html.escape(eyebrow)}</div>
            <h1>{html.escape(title)}</h1>
            <div class="hero-copy">{html.escape(description)}</div>
            <div class="hero-tags">{tags_html}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def metric_card(col, label: str, value):
    with col:
        st.markdown(
            f"""
            <div class="metric-card">
                <div class="metric-label">{html.escape(label)}</div>
                <div class="metric-value">{html.escape(str(value))}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def render_chips(items, css_class: str = "skill-chip"):
    if not items:
        st.caption("Nothing to display yet.")
        return
    markup = "".join(
        f'<span class="{css_class}">{html.escape(str(item))}</span>'
        for item in sorted(items)
    )
    st.markdown(markup, unsafe_allow_html=True)


# ---------- navigation ----------

def go_to(page: str):
    """Callback: switch the sidebar page. Safe to use as on_click."""
    st.session_state[st.session_state["nav_key"]] = page


def nav_button(label: str, page: str, key: str):
    st.button(
        label, key=key, use_container_width=True,
        on_click=go_to, args=(page,),
    )


# ---------- flash messages (survive st.rerun) ----------

def flash(message: str, kind: str = "success"):
    st.session_state["_flash"] = (kind, message)


def show_flash():
    item = st.session_state.pop("_flash", None)
    if item:
        kind, message = item
        getattr(st, kind, st.info)(message)


# ---------- pagination ----------

def reset_page_on_change(key: str, signature) -> int:
    """Return the current page; reset to 1 when the filters change."""
    sig_key = f"{key}_sig"
    if st.session_state.get(sig_key) != signature:
        st.session_state[sig_key] = signature
        st.session_state[key] = 1
    return st.session_state.setdefault(key, 1)


def _step(key: str, delta: int):
    st.session_state[key] = st.session_state.get(key, 1) + delta


def pager(key: str, total: int, limit: int):
    pages = max(1, math.ceil(total / limit))
    current = st.session_state.get(key, 1)

    left, middle, right = st.columns([1, 2, 1])
    left.button(
        "← Previous", key=f"{key}_prev", disabled=current <= 1,
        on_click=_step, args=(key, -1), use_container_width=True,
    )
    middle.markdown(
        f"<div style='text-align:center;padding-top:9px'>"
        f"Page {current} of {pages}</div>",
        unsafe_allow_html=True,
    )
    right.button(
        "Next →", key=f"{key}_next", disabled=current >= pages,
        on_click=_step, args=(key, 1), use_container_width=True,
    )