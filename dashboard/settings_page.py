import streamlit as st
from sqlalchemy import select

from backend import models as m
from backend import repositories as repo
from backend.database import check_connection
from config.settings import get_settings
from customizers.customizer_registry import registry
from dashboard.common import ai_manager, db, df_table, friendly_error, gmail_client, page_header, settings
from document_processing.document_converter import available_backends
from integrations.gmail_client import GmailError
from services import credential_service as creds
from services.secure_store import SecretStoreError


def render_integrations() -> None:
    page_header("Integrations", "Gmail OAuth, AI providers and document converters")
    st.subheader("Gmail")
    g = gmail_client()
    status = g.status()
    st.write(("✅ Connected as **" + status["email"] + "**") if status["connected"] else "❌ Not connected - " + status["message"])
    c1, c2 = st.columns(2)
    if c1.button("Connect Gmail (opens browser)", disabled=not g.credentials_present()):
        try:
            st.success(f"Connected: {g.connect()}")
        except GmailError as exc:
            st.error(str(exc))
    if c2.button("Disconnect"):
        g.disconnect()
        st.rerun()
    if not g.credentials_present():
        st.info("Setup: Google Cloud Console > enable Gmail API > OAuth consent screen > Credentials > OAuth client ID (Desktop app) > "
                "download JSON and save as `credentials.json` in the project folder (see README).")

    st.subheader("API keys (encrypted storage)")
    st.caption("Keys in .env always win. Keys saved here are Fernet-encrypted in the database using SECRET_KEY from .env.")
    if not get_settings().secret_key:
        from cryptography.fernet import Fernet
        st.warning("SECRET_KEY is not set in .env, so keys cannot be stored here. Generate one, add it to .env and restart:")
        if st.button("Generate a SECRET_KEY"):
            st.code(Fernet.generate_key().decode())
    else:
        with db() as s:
            hints = creds.stored_hints(s)
            k1, k2, k3 = st.columns([1, 2, 1])
            prov = k1.selectbox("Provider", list(creds.PROVIDERS), key="cred_provider")
            key = k2.text_input("API key", type="password", key="cred_key")
            if k3.button("Save key"):
                try:
                    creds.save_api_key(s, prov, key)
                    st.success(f"Saved {prov} key.")
                except (ValueError, SecretStoreError) as exc:
                    st.error(str(exc))
            for p, hint in hints.items():
                c1, c2 = st.columns([3, 1])
                c1.write(f"**{p}**: {hint}")
                if c2.button("Delete", key=f"delk{p}"):
                    creds.delete_api_key(s, p)
                    st.rerun()

    st.subheader("AI providers")
    mgr = ai_manager()
    rows = []
    for name, client in mgr.clients.items():
        ok, msg = client.validate_key_format()
        rows.append({"Provider": name, "Model": client.model, "Key set": client.configured, "Key format": "ok" if ok else msg})
    df_table(rows)
    pick = st.selectbox("Test connection", list(mgr.clients))
    if st.button("Run connection test"):
        ok, msg = mgr.clients[pick].test_connection()
        (st.success if ok else st.error)(msg)

    st.subheader("Document conversion backends")
    df_table([{"Backend": k, "Available": v} for k, v in available_backends().items()])
    st.caption("Playwright is installed for authorized browser workflows only (never used for LinkedIn automation).")


def render_settings() -> None:
    page_header("Settings", "Runtime options (persistent defaults live in .env)")
    cfg = settings()
    ov = st.session_state.setdefault("overrides", {})
    c1, c2 = st.columns(2)
    ov["email_test_mode"] = c1.toggle("Email test mode", cfg.email_test_mode, help="Redirect all emails to the test address")
    ov["email_test_address"] = c2.text_input("Test address", cfg.email_test_address)
    ov["followup_wait_days"] = int(c1.number_input("Follow-up waiting period (days)", 1, 60, cfg.followup_wait_days))
    prov = ["gemini", "groq", "openrouter"]
    ov["preferred_ai_provider"] = c2.selectbox("Preferred AI provider", prov, prov.index(cfg.preferred_ai_provider) if cfg.preferred_ai_provider in prov else 0)
    st.caption("API keys are read from .env only and are never displayed or stored in the database.")

    st.subheader("System")
    ok, msg = check_connection()
    (st.success if ok else st.error)(msg)
    st.write("Registered resume customizers: " + ", ".join(registry.keys()))

    st.subheader("Audit log")
    with db() as s:
        rows = [{"When": a.created_at.strftime("%Y-%m-%d %H:%M"), "Actor": a.actor, "Action": a.action, "Entity": a.entity_type}
                for a in s.scalars(select(m.ActivityLog).order_by(m.ActivityLog.created_at.desc()).limit(100))]
        df_table(rows)
        st.subheader("Data deletion")
        st.caption("Permanently removes a recruiter's outreach history, or an entire candidate profile with files.")
        cands = repo.list_candidates(s)
        if cands:
            sel = st.selectbox("Candidate to erase", [c.full_name for c in cands])
            ok = st.checkbox("I confirm this cannot be undone")
            if st.button("Erase candidate data", disabled=not ok):
                try:
                    repo.delete_candidate(s, cands[[c.full_name for c in cands].index(sel)].id, confirm=True)
                    st.success("Erased.")
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    st.error(friendly_error(exc))
