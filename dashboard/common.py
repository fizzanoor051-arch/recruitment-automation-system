"""Shared dashboard helpers: theme CSS, DB access, auth gate, runtime settings, cached clients."""
from __future__ import annotations

import dataclasses
import hmac

import pandas as pd
import streamlit as st

from backend.database import init_db, session_scope
from config.settings import Settings, get_settings

CSS = """
<style>
:root{--bg:#14151c;--card:#1d1f2b;--line:#2c2f42;--txt:#e8e9f5;--mut:#8b8da8;--purple:#8b7cf6;--blue:#4cc9f0}
.stApp{background:var(--bg);color:var(--txt)}
[data-testid="stSidebar"]{background:#101119;border-right:1px solid var(--line)}
h1,h2,h3{letter-spacing:-.01em}
.page-title{font-size:30px;font-weight:700;background:linear-gradient(90deg,var(--purple),var(--blue));-webkit-background-clip:text;color:transparent;margin-bottom:0}
.page-sub{color:var(--mut);margin:0 0 18px}
.kcard{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px}
.kcard .k{color:var(--mut);font-size:12px;text-transform:uppercase;letter-spacing:.07em}
.kcard .v{font-size:28px;font-weight:650;margin-top:4px}
.badge{display:inline-block;padding:2px 10px;border-radius:999px;font-size:12px;border:1px solid var(--line)}
.b-ok{color:#5be3a1;border-color:#2f6b52}.b-warn{color:#ffcf6b;border-color:#6b5a2f}.b-err{color:#ff7b8a;border-color:#6b2f3a}.b-info{color:var(--blue);border-color:#2f5b6b}
div[data-testid="stMetric"]{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 16px}
.stButton>button{border-radius:10px;border:1px solid var(--line)}
.stButton>button[kind="primary"]{background:linear-gradient(90deg,#6d5ce8,#3aa8d8);border:0}
</style>
"""

_initialised = False


def setup_page() -> None:
    global _initialised
    st.markdown(CSS, unsafe_allow_html=True)
    if not _initialised:
        init_db()
        _initialised = True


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
    st.markdown("<p class='page-title'>Sign in</p>", unsafe_allow_html=True)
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
    st.markdown(f"<p class='page-title'>{title}</p><p class='page-sub'>{sub}</p>", unsafe_allow_html=True)


def badge(text: str, kind: str = "info") -> str:
    return f"<span class='badge b-{kind}'>{text}</span>"


STATUS_KIND = {"sent": "ok", "delivered": "ok", "follow_up_due": "warn", "replied": "ok", "approved": "info", "draft": "warn", "failed": "err", "unsubscribed": "err", "closed": "info"}


def kcards(items: list[tuple[str, object]], cols: int = 5) -> None:
    for i in range(0, len(items), cols):
        row = st.columns(cols)
        for c, (k, v) in zip(row, items[i:i + cols]):
            c.markdown(f"<div class='kcard'><div class='k'>{k}</div><div class='v'>{v}</div></div>", unsafe_allow_html=True)


def df_table(rows: list[dict], empty: str = "Nothing here yet.") -> None:
    if rows:
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    else:
        st.info(empty)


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
