import streamlit as st
from sqlalchemy import select

from backend import models as m
from dashboard.common import db, df_table, kcards, page_header, settings
from services.analytics import compute_metrics, load_frames
from services.notification_service import collect_notifications


def render() -> None:
    page_header("Overview", "Your outreach pipeline at a glance")
    with db() as s:
        met = compute_metrics(load_frames(s))
        notes = collect_notifications(s)
        recent = [{"when": a.created_at.strftime("%Y-%m-%d %H:%M"), "action": a.action, "entity": a.entity_type}
                  for a in s.scalars(select(m.ActivityLog).order_by(m.ActivityLog.created_at.desc()).limit(10))]
    kcards([("Candidates", met["total_candidates"]), ("Opportunities", met["total_opportunities"]),
            ("Recruiters", met["total_recruiters"]), ("Emails sent", met["emails_sent"]), ("Replies", met["replies"]),
            ("Drafts", met["drafts"]), ("Follow-ups sent", met["followups_sent"]), ("Failed", met["failed"]),
            ("Reply rate", f"{met['reply_rate']}%"), ("Conversion", f"{met['conversion_rate']}%")])
    st.write("")
    left, right = st.columns([1, 1])
    with left:
        st.subheader("Needs your attention")
        if not notes:
            st.success("All caught up.")
        for n in notes:
            {"warning": st.warning, "success": st.success, "error": st.error}.get(n["level"], st.info)(f"{n['title']}  →  {n['page']}")
    with right:
        st.subheader("Recent activity")
        df_table(recent, "No activity yet. Start by adding a candidate.")
    if settings().email_test_mode:
        st.info("Test mode is ON: every email is redirected to the configured test address.")
