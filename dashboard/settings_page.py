import streamlit as st
from sqlalchemy import select

from backend import models as m
from backend import repositories as repo
from backend.database import check_connection
from config.settings import get_settings
from customizers.customizer_registry import registry
from dashboard.common import (
    ai_manager,
    db,
    df_table,
    friendly_error,
    gmail_client,
    page_header,
)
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
    from services import doc_health
    df_table([{"Library / tool": k, "Installed": v} for k, v in doc_health.library_status().items()])
    t = st.columns(4)
    tests = [("Test PDF parsing", doc_health.test_pdf_parsing), ("Test DOCX parsing", doc_health.test_docx_parsing),
             ("Test PDF-to-DOCX", doc_health.test_pdf_to_docx), ("Test DOCX-to-PDF", doc_health.test_docx_to_pdf)]
    for col, (label, fn) in zip(t, tests):
        if col.button(label, key=f"dh_{label}"):
            with st.spinner(label):
                res = fn()
            (col.success if res.ok else col.error)(res.message)
            if res.warning:
                col.warning(res.warning)
    st.caption("Playwright is installed for authorized browser workflows only (never used for LinkedIn automation).")


def _env_status() -> dict[str, bool]:
    import os
    return {k: bool(os.getenv(k)) for k in ("SECRET_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "ADMIN_PASSWORD")}


def render_settings() -> None:
    import json

    from services import app_settings as aps

    page_header("Settings", "Saved to data/app_settings.json and applied to every page and sender. Secrets are never stored here.")
    st.session_state.pop("overrides", None)  # legacy session-only overrides are replaced by persisted settings
    cur = aps.load()
    with st.form("settings_form"):
        t1, t2, t3, t4, t5 = st.tabs(["Email", "Job filters", "AI", "Candidate defaults", "Security"])
        with t1:
            a, b = st.columns(2)
            test_mode = a.toggle("Email test mode (recommended)", cur["email_test_mode"],
                                 help="All emails are redirected to the test recipient.")
            test_addr = b.text_input("Test recipient", cur["email_test_address"])
            daily = a.number_input("Daily live send limit", 0, 500, cur["daily_send_limit"])
            delay = b.number_input("Delay between sends (seconds)", 0, 3600, cur["send_delay_seconds"])
            cc = a.text_input("Default CC (comma separated)", cur["default_cc"])
            bcc = b.text_input("Default BCC (comma separated)", cur["default_bcc"])
            wait = a.number_input("Follow-up waiting period (days)", 1, 90, cur["followup_wait_days"])
            fmax = b.number_input("Follow-up count limit", 0, 5, cur["followup_max_count"])
            sig = st.text_area("Email signature", cur["email_signature"], height=90)
        with t2:
            a, b = st.columns(2)
            usa = a.checkbox("USA-based jobs only", cur["filter_usa_only"])
            c2c = a.checkbox("C2C only", cur["filter_c2c_only"])
            contract = a.checkbox("Contract only", cur["filter_contract_only"])
            h24 = b.checkbox("Only jobs verified posted in last 24 hours", cur["filter_last_24h"])
            need_email = b.checkbox("Require explicitly published recruiter email", cur["filter_require_recruiter_email"])
            mn = a.number_input("Minimum experience (years)", 0, 60, cur["filter_min_experience"])
            mx = b.number_input("Maximum experience (years)", 0, 60, cur["filter_max_experience"])
            excl = st.text_area("Excluded keywords (comma or line separated)", ", ".join(cur["filter_excluded_keywords"]))
            req = st.text_area("Required skills", ", ".join(cur["filter_required_skills"]))
            roles = st.text_area("Target role keywords", ", ".join(cur["filter_target_roles"]))
        with t3:
            a, b = st.columns(2)
            provs = ["gemini", "groq", "openrouter"]
            prov = a.selectbox("Preferred provider", provs, provs.index(cur["preferred_ai_provider"]))
            model = b.text_input("Preferred model (blank = provider default)", cur["preferred_ai_model"])
            temp = a.slider("Temperature", 0.0, 2.0, float(cur["ai_temperature"]), 0.05)
            tokens = b.number_input("Max tokens", 64, 32000, cur["ai_max_tokens"])
        with t4:
            with db() as s_:
                cands = repo.list_candidates(s_, status="active")
                labels = {"(none)": ""} | {f"{c.full_name} <{c.email}>": c.id for c in cands}
            keys = list(labels)
            idx = list(labels.values()).index(cur["default_candidate_id"]) if cur["default_candidate_id"] in labels.values() else 0
            default_c = st.selectbox("Default candidate", keys, idx)
            default_loc = st.text_input("Default location", cur["default_location"])
        with t5:
            a, b = st.columns(2)
            upl = a.number_input("Max upload size (MB)", 1, 50, cur["max_upload_mb"])
            types = b.multiselect("Allowed document types", ["pdf", "docx"], cur["allowed_document_types"])
            audit = a.checkbox("Audit logging enabled", cur["audit_log_enabled"])
            env = _env_status()
            b.write("SECRET_KEY: " + ("✅ set (credentials encrypted at rest)" if env["SECRET_KEY"] else "❌ not set"))
        submitted = st.form_submit_button("Save settings", type="primary")
    if submitted:
        try:
            aps.save({
                "email_test_mode": test_mode, "email_test_address": test_addr, "daily_send_limit": daily,
                "send_delay_seconds": delay, "default_cc": cc, "default_bcc": bcc, "followup_wait_days": wait,
                "followup_max_count": fmax, "email_signature": sig, "filter_usa_only": usa, "filter_c2c_only": c2c,
                "filter_contract_only": contract, "filter_last_24h": h24, "filter_require_recruiter_email": need_email,
                "filter_min_experience": mn, "filter_max_experience": mx, "filter_excluded_keywords": excl,
                "filter_required_skills": req, "filter_target_roles": roles, "preferred_ai_provider": prov,
                "preferred_ai_model": model, "ai_temperature": temp, "ai_max_tokens": tokens,
                "default_candidate_id": labels[default_c], "default_location": default_loc, "max_upload_mb": upl,
                "allowed_document_types": types, "audit_log_enabled": audit})
            st.success("Settings saved to disk and applied.")
        except aps.SettingsValidationError as exc:
            for e in exc.errors:
                st.error(e)

    b1, b2, b3 = st.columns(3)
    if b1.button("Test configuration"):
        icon = {"ok": "✅", "warn": "⚠️", "error": "❌"}
        for name, level, msg in aps.run_checks(aps.load(), _env_status()):
            st.write(f"{icon[level]} **{name}** - {msg}")
    b2.download_button("Export configuration (no secrets)", json.dumps(aps.sanitized_export(aps.load(), _env_status()), indent=2),
                       file_name="recruitment_config.json", mime="application/json")
    with b3.popover("Reset to defaults"):
        st.warning("This restores every setting above to its default (test mode ON). Records are not affected.")
        if st.button("Yes, reset settings", key="confirm_reset_settings"):
            aps.reset()
            st.success("Settings reset.")
            st.rerun()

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
