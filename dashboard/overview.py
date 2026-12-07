"""Overview: live pipeline dashboard. Every number comes from services.overview_data (database queries)."""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st
from sqlalchemy import text

from dashboard.common import ai_manager, db, df_table, friendly_error, gmail_client, goto, kcards, nav_button, page_header, settings
from services import doc_health
from services.overview_data import load_snapshot, recent_events

LEVEL_ICON = {"error": "🔴", "warning": "🟠", "info": "🔵", "success": "🟢"}


def _integration_health() -> list[dict]:
    rows = []
    try:
        with db() as s:
            s.execute(text("SELECT 1"))
        rows.append({"Integration": "Database", "Status": "Connected", "Detail": settings().database_url.split("@")[-1][:60]})
    except Exception as exc:  # noqa: BLE001
        rows.append({"Integration": "Database", "Status": "Error", "Detail": str(exc)[:120]})
    g = gmail_client().status()
    rows.append({"Integration": "Gmail", "Status": "Connected" if g["connected"] else "Not connected",
                 "Detail": g["email"] or g["message"]})
    mgr = ai_manager()
    names = mgr.configured_providers()
    rows.append({"Integration": "AI provider", "Status": "Configured" if names else "Not configured",
                 "Detail": ", ".join(names) if names else "Set a Gemini/Groq/OpenRouter key in Integrations or .env"})
    libs = doc_health.library_status()
    ok = [k for k, v in libs.items() if v]
    rows.append({"Integration": "Document conversion", "Status": "Available" if ok else "Unavailable",
                 "Detail": ", ".join(f"{k}: {'yes' if v else 'no'}" for k, v in libs.items())})
    return rows


def render() -> None:
    page_header("Overview", "Live status of the whole recruitment pipeline")
    cfg = settings()

    top = st.columns([1, 1, 1, 1, 1, 1])
    with top[0]:
        nav_button("➕ Add Candidate", "Candidates", "ov_add_cand", True)
    with top[1]:
        nav_button("➕ Add Job", "Job Opportunities", "ov_add_job")
    with top[2]:
        nav_button("➕ Add Recruiter", "Recruiters", "ov_add_rec")
    with top[3]:
        nav_button("📝 Review Drafts", "Email Outreach", "ov_drafts")
    with top[4]:
        nav_button("🔁 Review Follow-ups", "Follow-ups", "ov_fu")
    with top[5]:
        refresh = st.button("🔄 Refresh Dashboard", key="ov_refresh", use_container_width=True)
    if refresh:
        st.session_state.pop("ov_sync_msg", None)
        st.rerun()

    gmail = gmail_client().status()
    mgr = ai_manager()
    ai_names = mgr.configured_providers()

    sync_col, _ = st.columns([1, 3])
    if sync_col.button("📥 Sync Replies (read-only)", key="ov_sync", disabled=not gmail["connected"],
                       help=None if gmail["connected"] else "Connect Gmail in Integrations first"):
        try:
            from services.imap_reply_detector import sync_gmail
            with db() as s:
                r = sync_gmail(s, gmail_client(), 30)
            st.session_state["ov_sync_msg"] = ("ok", f"Checked {r.checked} message(s): {r.replies} new reply(ies), "
                                               f"{r.bounces} bounce(s), {r.unsubscribes} unsubscribe(s)." + (f" Errors: {'; '.join(r.errors)}" if r.errors else ""))
        except Exception as exc:  # noqa: BLE001
            st.session_state["ov_sync_msg"] = ("err", friendly_error(exc))
    msg = st.session_state.get("ov_sync_msg")
    if msg:
        (st.success if msg[0] == "ok" else st.error)(msg[1])

    try:
        with db() as session:
            snap = load_snapshot(session, wait_days=cfg.followup_wait_days, gmail_connected=gmail["connected"],
                                 ai_configured=bool(ai_names))
            events = recent_events(session)
    except Exception as exc:  # noqa: BLE001
        st.error("The overview could not load its data.")
        st.caption(friendly_error(exc))
        return

    if cfg.email_test_mode:
        if cfg.email_test_address:
            st.success(f"TEST MODE is ON - all emails are routed to {cfg.email_test_address}.")
        else:
            st.warning("TEST MODE is ON but no test recipient is set in Settings; sending is blocked.")
    else:
        st.error("LIVE MODE is ON - approved emails will reach real recruiters.")

    kcards([
        ("Total candidates", snap["candidates"]), ("Job opportunities", snap["jobs"]),
        ("Qualified opportunities", snap["qualified"]), ("Total recruiters", snap["recruiters"]),
        ("Pending recruiters", snap["pending_recruiters"]),
        ("Outreach drafts", snap["drafts"]), ("Initial emails sent", snap["sent"]), ("Replies received", snap["replied"]),
        ("Follow-ups due", snap["followups_due"]), ("Follow-ups sent", snap["followups_sent"]),
        ("Failed emails", snap["failed"]), ("Unsubscribed", snap["unsubscribed"]),
        ("Reply rate", f"{snap['reply_rate']}%"), ("Conversion rate", f"{snap['conversion_rate']}%"),
    ], cols=5)
    st.caption(f"Reply rate = {snap['replied_real']} replied / {snap['reply_rate_den']} real initial emails sent (test sends excluded). "
               f"Conversion = replied opportunities / {snap['conversion_den']} contacted opportunities.")

    left, right = st.columns([3, 2])
    with left:
        st.subheader("Pipeline funnel")
        funnel = pd.DataFrame(snap["funnel"])
        if funnel["Count"].sum() == 0:
            st.info("The funnel fills as you add jobs and send outreach.")
        else:
            try:
                import plotly.graph_objects as go
                fig = go.Figure(go.Funnel(y=funnel["Stage"], x=funnel["Count"], textinfo="value+percent initial",
                                          marker={"color": ["#8b7cf6", "#7a8cf2", "#4cc9f0", "#4fd1c5", "#5be3a1", "#ffcf6b", "#ff9f6b"]}))
                fig.update_layout(template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                                  height=360, margin={"l": 10, "r": 10, "t": 10, "b": 10})
                st.plotly_chart(fig, use_container_width=True)
            except ImportError:
                st.bar_chart(funnel.set_index("Stage"))
    with right:
        st.subheader("Needs attention")
        if not snap["attention"]:
            st.success("Nothing needs attention.")
        for i, it in enumerate(snap["attention"]):
            c1, c2 = st.columns([4, 1])
            c1.markdown(f"{LEVEL_ICON.get(it['level'], '•')} {it['text']}")
            if c2.button("Open", key=f"att{i}"):
                goto(it["page"])

    st.subheader("Recent activity")
    df_table(events, "No outreach activity yet. Add a candidate, a job and a recruiter to begin.")

    st.subheader("Integration health")
    df_table(_integration_health())
    st.caption(f"Snapshot: {datetime.now().astimezone():%Y-%m-%d %H:%M %Z}")
