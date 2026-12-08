"""Streamlit entry point:  streamlit run app.py"""
import streamlit as st

st.set_page_config(page_title="Recruitment Automation", page_icon="📨", layout="wide")

from config.logging_config import get_logger
from dashboard import (
    analytics_page,
    candidates,
    followups,
    opportunities,
    outreach,
    overview,
    recruiters,
    resume_studio,
    settings_page,
)
from dashboard.common import (
    ai_manager,
    gmail_client,
    require_login,
    settings,
    setup_page,
)
from dashboard.theme import sidebar_brand_html, sidebar_footer_html

log = get_logger("app")
setup_page()

PAGES = {
    "📊 Overview": overview.render,
    "👤 Candidates": candidates.render,
    "💼 Job Opportunities": opportunities.render,
    "🧑‍💼 Recruiters": recruiters.render,
    "📄 Resume Studio": resume_studio.render,
    "✨ AI Customization": resume_studio.render_customization,
    "✉️ Email Outreach": outreach.render,
    "🔁 Follow-ups": followups.render,
    "💬 Reply Management": followups.render_replies,
    "📈 Analytics": analytics_page.render,
    "🔌 Integrations": settings_page.render_integrations,
    "⚙️ Settings": settings_page.render_settings,
}

if require_login():
    st.sidebar.markdown(sidebar_brand_html(settings().email_test_mode), unsafe_allow_html=True)
    if "pending_nav" in st.session_state:  # set by dashboard.common.goto() before the radio widget is built
        st.session_state["nav"] = st.session_state.pop("pending_nav")
    choice = st.sidebar.radio("Navigation", list(PAGES), key="nav", label_visibility="collapsed")
    try:
        _gm, _ai = gmail_client().status()["connected"], ai_manager().configured_providers()
    except Exception:  # noqa: BLE001  (footer is cosmetic; never block the page)
        _gm, _ai = False, []
    st.sidebar.markdown(sidebar_footer_html(_gm, _ai), unsafe_allow_html=True)
    try:
        PAGES[choice]()
    except Exception as exc:
        from dashboard.common import friendly_error
        log.exception("Page %s failed", choice)
        st.error(friendly_error(exc))
