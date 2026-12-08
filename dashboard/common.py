"""Shared dashboard helpers: theme CSS, DB access, auth gate, runtime settings, cached clients."""
from __future__ import annotations

import dataclasses
import hmac

import pandas as pd
import streamlit as st

from backend.database import init_db, session_scope
from config.settings import Settings, get_settings
from dashboard.theme import CSS, empty_html, kcard_html, page_header_html

_initialised = False


def setup_page() -> None:
    global _initialised
    st.markdown(CSS, unsafe_allow_html=True)
    _register_plotly_theme()
    if not _initialised:
        init_db()
        _initialised = True


def _register_plotly_theme() -> None:
    try:
        import plotly.graph_objects as go
        import plotly.io as pio
        pio.templates["outreach"] = go.layout.Template(layout={
            "colorway": ["#8b7cf6", "#4cc9f0", "#5be3a1", "#ffcf6b", "#ff8fa3", "#7aa2ff"],
            "font": {"family": "Inter, sans-serif", "color": "#d7daf2"},
            "paper_bgcolor": "rgba(0,0,0,0)", "plot_bgcolor": "rgba(0,0,0,0)",
            "xaxis": {"gridcolor": "rgba(255,255,255,.06)", "zerolinecolor": "rgba(255,255,255,.08)"},
            "yaxis": {"gridcolor": "rgba(255,255,255,.06)", "zerolinecolor": "rgba(255,255,255,.08)"},
            "title": {"font": {"size": 15}}, "hoverlabel": {"bgcolor": "#171a2d", "font": {"color": "#fff"}}})
        pio.templates.default = "outreach"
    except ImportError:
        pass


def settings() -> Settings:
    """Environment settings plus session-level overrides chosen in Settings page."""
    return dataclasses.replace(get_settings(), **st.session_state.get("overrides", {}))


def db():
    return session_scope()


def require_login() -> bool:
    """Access control for sensitive candidate data. If ADMIN_PASSWORD is empty the app is open (local use only)."""
    pw = get_settings().admin_password
    if not pw:
        return True
    if st.session_state.get("authed"):
        return True
    st.markdown("<div class='hero'><p class='page-title'>Sign in</p><p class='page-sub'>Candidate data is protected</p></div>", unsafe_allow_html=True)
    entered = st.text_input("Admin password", type="password")
    if st.button("Sign in", type="primary"):
        if hmac.compare_digest(entered.encode(), pw.encode()):
            st.session_state["authed"] = True
            st.rerun()
        else:
            st.error("Incorrect password.")
    return False


NAV_PAGES = ["📊 Overview", "👤 Candidates", "💼 Job Opportunities", "🧑‍💼 Recruiters", "📄 Resume Studio",
             "✨ AI Customization", "✉️ Email Outreach", "🔁 Follow-ups", "💬 Reply Management", "📈 Analytics",
             "🔌 Integrations", "⚙️ Settings"]


def goto(page: str) -> None:
    """Switch the sidebar page. `page` is a label from NAV_PAGES or a unique word such as 'Candidates'."""
    target = next((p for p in NAV_PAGES if p == page or page.lower() in p.lower()), None)
    if target is None:
        raise ValueError(f"Unknown page: {page}")
    st.session_state["pending_nav"] = target
    st.rerun()


def nav_button(label: str, page: str, key: str, primary: bool = False) -> None:
    if st.button(label, key=key, use_container_width=True, type="primary" if primary else "secondary"):
        goto(page)


def page_header(title: str, sub: str = "") -> None:
    st.markdown(page_header_html(title, sub), unsafe_allow_html=True)


def section(title: str) -> None:
    st.markdown(f"<div class='sec'>{title}</div>", unsafe_allow_html=True)


def empty_state(message: str, icon: str = "🗂️") -> None:
    st.markdown(empty_html(message, icon), unsafe_allow_html=True)


def badge(text: str, kind: str = "info") -> str:
    return f"<span class='badge b-{kind}'>{text}</span>"


STATUS_KIND = {"sent": "ok", "delivered": "ok", "follow_up_due": "warn", "replied": "ok", "approved": "info", "draft": "warn", "failed": "err", "unsubscribed": "err", "closed": "info"}


def kcards(items: list[tuple[str, object]], cols: int = 5) -> None:
    for i in range(0, len(items), cols):
        row = st.columns(cols)
        for j, (c, (k, v)) in enumerate(zip(row, items[i:i + cols])):
            c.markdown(kcard_html(k, v, i + j), unsafe_allow_html=True)


def df_table(rows: list[dict], empty: str = "Nothing here yet.") -> None:
    if rows:
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    else:
        empty_state(empty)


def friendly_error(exc: Exception) -> str:
    from backend.repositories import DuplicateError, NotFoundError
    from document_processing.docx_parser import InvalidResumeError
    from integrations.ai_manager import NoAIProviderError
    from integrations.gmail_client import GmailError
    from services.file_security import UploadError
    if isinstance(exc, (DuplicateError, NotFoundError, InvalidResumeError, NoAIProviderError, GmailError, UploadError, PermissionError, ValueError)):
        return str(exc)
    return "Something went wrong. Details were written to logs/app.log."


@st.cache_resource
def gmail_client():
    from integrations.gmail_client import GmailClient
    return GmailClient()


def ai_manager():
    from integrations.ai_manager import AIManager
    from services.credential_service import load_api_keys
    try:
        with db() as s:
            stored = load_api_keys(s)
    except Exception:  # noqa: BLE001 - missing SECRET_KEY etc. must not break the page
        stored = {}
    return AIManager(settings(), key_overrides=stored)
