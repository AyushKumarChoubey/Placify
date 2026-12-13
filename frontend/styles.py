import streamlit as st

CSS = """
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Manrope:wght@600;700;800&display=swap');

:root {
    --navy: #0F2A4A;
    --navy-deep: #0A1B33;
    --sky: #38BDF8;
    --sky-dark: #0284C7;
    --sky-pale: #EAF6FD;
    --amber-pale: #FFF4E0;
    --amber-text: #92560B;
    --page: #F4F7FB;
    --surface: #FFFFFF;
    --text: #1B2B41;
    --muted: #6B7A90;
    --border: #E3EAF2;
    --radius: 16px;
    --shadow-sm: 0 1px 3px rgba(15, 42, 74, 0.06);
    --shadow-md: 0 10px 30px rgba(15, 42, 74, 0.08);
}

/* ---------- BASE ---------- */
html, body, .stApp, [class*="css"] {
    font-family: 'Inter', sans-serif;
}
.stApp { background: var(--page); color: var(--text); }
[data-testid="stMainBlockContainer"] {
    max-width: 1280px;
    padding-top: 2.2rem;
    padding-bottom: 3rem;
}
h1, h2, h3, h4 {
    font-family: 'Manrope', sans-serif;
    color: var(--navy);
    letter-spacing: -0.03em;
    font-weight: 800;
}
h1 { font-size: clamp(1.9rem, 3.5vw, 2.8rem) !important; line-height: 1.12 !important; }
h2 { font-size: clamp(1.4rem, 2.5vw, 1.8rem) !important; }
h3 { font-size: 1.1rem !important; letter-spacing: -0.015em; }
p, li, label { line-height: 1.6; }
[data-testid="stMain"] p,
[data-testid="stMain"] li,
[data-testid="stMain"] label,
[data-testid="stWidgetLabel"] p { color: var(--text); }
a { color: var(--sky-dark); font-weight: 600; text-decoration: none; }
a:hover { text-decoration: underline; }
hr { border-color: var(--border); }

/* Hide secondary chrome without removing Streamlit's sidebar controls */
[data-testid="stDeployButton"],
.stDeployButton, #MainMenu,
[data-testid="stAppDeployButton"], .stAppDeployButton { display: none !important; }
[data-testid="stHeader"] { background: transparent; }
[data-testid="stSidebarCollapseButton"],
[data-testid="stExpandSidebarButton"],
[data-testid="stSidebarCollapsedControl"],
[data-testid="collapsedControl"],
button[aria-label="Expand sidebar"],
button[aria-label="Collapse sidebar"] {
    display: flex !important;
    visibility: visible !important;
    opacity: 1 !important;
    pointer-events: auto !important;
}
button[aria-label="Expand sidebar"],
button[aria-label="Expand sidebar"] [data-testid="stIconMaterial"] {
    color: var(--navy) !important;
}
/* ---------- SIDEBAR ---------- */
[data-testid="stSidebar"] {
    background: linear-gradient(180deg, var(--navy-deep), var(--navy));
    border-right: none;
}
[data-testid="stSidebar"] * { color: #DCE8F5; }
[data-testid="stSidebar"] [data-testid="stWidgetLabel"] p {
    color: #8FA8C4; font-size: 0.72rem; font-weight: 700;
    letter-spacing: 0.12em; text-transform: uppercase;
}
[data-testid="stSidebar"] hr { border-color: rgba(255,255,255,0.12); }
[data-testid="stSidebar"] [role="radiogroup"] { gap: 4px; }
[data-testid="stSidebar"] [role="radiogroup"] label {
    padding: 9px 12px; border-radius: 10px;
    border: 1px solid transparent;
    transition: background .15s ease, border-color .15s ease;
}
[data-testid="stSidebar"] [role="radiogroup"] label:hover {
    background: rgba(56, 189, 248, 0.10);
}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {
    background: rgba(56, 189, 248, 0.18);
    border-color: rgba(56, 189, 248, 0.40);
}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) p {
    color: #7DD3FC; font-weight: 700;
}
[data-testid="stSidebar"] .stButton > button {
    background: rgba(255,255,255,0.06);
    border: 1px solid rgba(255,255,255,0.18);
    color: #E8F1FC;
}
[data-testid="stSidebar"] .stButton > button:hover {
    background: rgba(56,189,248,0.18);
    border-color: rgba(56,189,248,0.5);
}
.brand {
    font-family: 'Manrope', sans-serif; font-size: 1.75rem;
    font-weight: 800; color: #FFFFFF !important; letter-spacing: -0.03em;
}
.brand span { color: var(--sky) !important; }
.sidebar-note { color: #8FA8C4 !important; font-size: 0.85rem; margin-bottom: 10px; }

/* ---------- HERO ---------- */
.hero {
    position: relative; overflow: hidden;
    padding: clamp(24px, 4vw, 44px);
    margin-bottom: 26px;
    border-radius: 22px;
    background:
        radial-gradient(circle at 85% 20%, rgba(56,189,248,0.28), transparent 45%),
        linear-gradient(120deg, #0A1B33 0%, #0F2F55 60%, #0B5E8E 100%);
    box-shadow: var(--shadow-md);
}
.hero .eyebrow {
    color: #7DD3FC; font-size: 0.74rem; font-weight: 700;
    letter-spacing: 0.14em; text-transform: uppercase; margin-bottom: 6px;
}
.hero h1 { color: #FFFFFF !important; margin: 0 0 10px 0; padding: 0; }
.hero-copy { color: #CFE3F5; font-size: 1.05rem; max-width: 700px; line-height: 1.6; }
.hero-tags { margin-top: 18px; }
.hero-tag {
    display: inline-block; margin: 4px 8px 0 0; padding: 5px 13px;
    border-radius: 999px; font-size: 0.78rem; font-weight: 600;
    background: rgba(255,255,255,0.10); color: #D6EBFB;
    border: 1px solid rgba(255,255,255,0.20);
}

/* ---------- CARDS & CONTAINERS ---------- */
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]) {
    border-radius: var(--radius);
}
div[data-testid="stVerticalBlockBorderWrapper"] {
    background: var(--surface);
    border: 1px solid var(--border) !important;
    border-radius: var(--radius) !important;
    box-shadow: var(--shadow-sm);
    transition: box-shadow .2s ease, border-color .2s ease;
}
div[data-testid="stVerticalBlockBorderWrapper"]:hover {
    border-color: #BFE3F7 !important;
    box-shadow: var(--shadow-md);
}
[data-testid="stForm"] {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: clamp(16px, 2.5vw, 28px);
    box-shadow: var(--shadow-sm);
}
[data-testid="stExpander"] {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
}

/* ---------- METRIC CARDS ---------- */
.metric-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-left: 4px solid var(--sky);
    border-radius: 14px;
    padding: 18px 20px;
    box-shadow: var(--shadow-sm);
}
.metric-label {
    color: var(--muted); font-size: 0.72rem; font-weight: 700;
    letter-spacing: 0.1em; text-transform: uppercase;
}
.metric-value {
    color: var(--navy); font-family: 'Manrope', sans-serif;
    font-size: 1.9rem; font-weight: 800; margin-top: 2px;
}

/* ---------- CHIPS ---------- */
.skill-chip, .gap-chip {
    display: inline-block; padding: 5px 11px; margin: 3px 5px 3px 0;
    border-radius: 999px; font-size: 0.78rem; font-weight: 600;
}
.skill-chip { background: var(--sky-pale); color: #075985; border: 1px solid #CDEBFA; }
.gap-chip { background: var(--amber-pale); color: var(--amber-text); border: 1px solid #FBDDAA; }

/* ---------- BUTTONS ---------- */
.stButton > button,
.stDownloadButton > button,
[data-testid="stFormSubmitButton"] > button {
    min-height: 42px; border-radius: 10px;
    font-weight: 600; font-family: 'Inter', sans-serif;
    background: var(--surface); color: var(--navy);
    border: 1px solid #CBD7E5;
    transition: all .15s ease;
}
.stButton > button:hover,
.stDownloadButton > button:hover {
    border-color: var(--sky-dark); color: var(--sky-dark);
    transform: translateY(-1px);
}
.stButton > button[kind="primary"],
[data-testid="stFormSubmitButton"] > button[kind="primary"],
[data-testid="stBaseButton-primary"],
[data-testid="stBaseButton-primaryFormSubmit"] {
    background: linear-gradient(135deg, #0B6FA8, var(--sky-dark));
    color: #FFFFFF; border: none;
    box-shadow: 0 4px 12px rgba(2,132,199,0.28);
}
.stButton > button[kind="primary"]:hover,
[data-testid="stBaseButton-primary"]:hover,
[data-testid="stBaseButton-primaryFormSubmit"]:hover {
    color: #FFFFFF;
    box-shadow: 0 6px 16px rgba(2,132,199,0.38);
}
.stButton > button:disabled { opacity: 0.55; transform: none; }

/* ---------- INPUTS ---------- */
.stTextInput input, .stTextArea textarea, .stNumberInput input {
    background: #FFFFFF !important;
    color: var(--text) !important;
    -webkit-text-fill-color: var(--text) !important;
    border: 1px solid #CBD7E5 !important;
    border-radius: 10px !important;
}
.stTextInput input:focus, .stTextArea textarea:focus {
    border-color: var(--sky-dark) !important;
    box-shadow: 0 0 0 3px rgba(56,189,248,0.20) !important;
}
.stTextInput input:disabled { background: #F0F4F9 !important; color: var(--muted) !important;
    -webkit-text-fill-color: var(--muted) !important; }
.stTextInput input::placeholder, .stTextArea textarea::placeholder {
    color: #9AA8BA !important; -webkit-text-fill-color: #9AA8BA !important; opacity: 1;
}
[data-baseweb="select"] > div {
    background: #FFFFFF !important; border: 1px solid #CBD7E5 !important;
    border-radius: 10px !important; color: var(--text) !important;
}
[data-baseweb="select"] * { color: var(--text) !important; }
[data-baseweb="popover"] [role="listbox"], [data-baseweb="menu"] {
    background: #FFFFFF !important;
}
[role="option"] { color: var(--text) !important; }
[role="option"]:hover { background: var(--sky-pale) !important; }

/* ---------- TABS ---------- */
.stTabs [data-baseweb="tab-list"] { gap: 6px; border-bottom: 1px solid var(--border); }
.stTabs [data-baseweb="tab"] {
    height: 44px; padding: 0 16px; background: transparent;
    color: var(--muted); font-weight: 600; border-radius: 8px 8px 0 0;
}
.stTabs [aria-selected="true"] { color: var(--sky-dark) !important; }
.stTabs [data-baseweb="tab-highlight"] { background-color: var(--sky-dark) !important; }

/* ---------- ALERTS, TABLES, PROGRESS ---------- */
[data-testid="stAlert"] { border-radius: 12px; border: none; }
[data-testid="stDataFrame"], [data-testid="stTable"] {
    border: 1px solid var(--border); border-radius: 12px; overflow: hidden;
}
.stProgress > div > div > div > div {
    background: linear-gradient(90deg, var(--sky), var(--sky-dark));
}
.stCaption, [data-testid="stCaptionContainer"] { color: var(--muted) !important; }
.resume-preview {
    max-height: 420px;
    overflow: auto;
    padding: 14px 16px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--surface);
    color: var(--text) !important;
    font-family: 'Inter', sans-serif;
    font-size: 0.92rem;
    line-height: 1.65;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
}

/* ---------- FOOTER ---------- */
.footer { text-align: center; color: var(--muted); font-size: 0.85rem; padding: 14px 0; }

/* ---------- RESPONSIVE ---------- */
@media (max-width: 900px) {
    [data-testid="stMainBlockContainer"] { padding: 1.2rem 1rem 2rem; }
    .hero { padding: 24px 20px; border-radius: 18px; }
}
@media (max-width: 600px) {
    h1 { font-size: 1.7rem !important; }
    .metric-value { font-size: 1.5rem; }
    .stButton > button { width: 100%; }
}
"""


def inject_css() -> None:
    st.markdown(f"<style>{CSS}</style>", unsafe_allow_html=True)
