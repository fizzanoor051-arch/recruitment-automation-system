"""Streamlit entry point:  streamlit run app.py"""
import streamlit as st

st.set_page_config(page_title="Recruitment Automation", page_icon="📨", layout="wide")

from config.logging_config import get_logger  # noqa: E402
from dashboard import (analytics_page, candidates, followups, opportunities, outreach, overview, recruiters,  # noqa: E402
                       resume_studio, settings_page)
from dashboard.common import require_login, settings, setup_page  # noqa: E402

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
    st.sidebar.markdown("### 📨 Recruitment Automation")
    if settings().email_test_mode:
        st.sidebar.warning("TEST MODE: emails go to the test address only")
    if "pending_nav" in st.session_state:  # set by dashboard.common.goto() before the radio widget is built
        st.session_state["nav"] = st.session_state.pop("pending_nav")
    choice = st.sidebar.radio("Navigation", list(PAGES), key="nav", label_visibility="collapsed")
    try:
        PAGES[choice]()
    except Exception as exc:  # noqa: BLE001
        from dashboard.common import friendly_error
        log.exception("Page %s failed", choice)
        st.error(friendly_error(exc))
