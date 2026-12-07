from datetime import datetime, time

import plotly.express as px
import streamlit as st

from backend import repositories as repo
from dashboard.common import db, df_table, kcards, page_header, settings
from services import analytics as an

PLOT = dict(template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", colorway=["#8b7cf6", "#4cc9f0", "#5be3a1", "#ffcf6b"])


def render() -> None:
    page_header("Analytics", "Reply rates, role performance and monthly trends")
    with db() as s:
        frames = an.load_frames(s)
        cands = repo.list_candidates(s)
    f1, f2, f3 = st.columns(3)
    start = f1.date_input("From", value=None)
    end = f2.date_input("To", value=None)
    names = {"All candidates": None, **{c.full_name: c.id for c in cands}}
    cid = names[f3.selectbox("Candidate", list(names))]
    st_dt = datetime.combine(start, time.min) if start else None
    en_dt = datetime.combine(end, time.max) if end else None

    m = an.compute_metrics(frames, st_dt, en_dt, cid)
    kcards([("Candidates", m["total_candidates"]), ("Opportunities", m["total_opportunities"]), ("Recruiters", m["total_recruiters"]),
            ("Drafts", m["drafts"]), ("Sent", m["emails_sent"]), ("Replies", m["replies"]), ("Follow-ups", m["followups_sent"]),
            ("Failed", m["failed"]), ("Reply rate", f"{m['reply_rate']}%"), ("Conversion", f"{m['conversion_rate']}%")])
    st.caption("Reply rate = replies / emails really sent (test-mode excluded). Conversion = contacted opportunities that received a reply.")
    mon, cs, rs = (an.monthly_performance(frames, st_dt, en_dt, cid), an.candidate_stats(frames, st_dt, en_dt, cid),
                   an.role_stats(frames, st_dt, en_dt, cid))
    a, b = st.columns(2)
    if len(mon):
        a.plotly_chart(px.bar(mon, x="month", y=["sent", "replies"], barmode="group", title="Monthly performance").update_layout(**PLOT), use_container_width=True)
    else:
        a.info("No sent emails in this period.")
    if len(rs):
        b.plotly_chart(px.bar(rs, x="role", y="reply_rate", title="Reply rate by role (%)").update_layout(**PLOT), use_container_width=True)
    if len(cs):
        st.plotly_chart(px.bar(cs, x="candidate", y=["sent", "replies"], barmode="group", title="Candidate performance").update_layout(**PLOT), use_container_width=True)
    t1, t2 = st.columns(2)
    with t1:
        st.subheader("Candidates")
        df_table(cs.to_dict("records"))
    with t2:
        st.subheader("Roles")
        df_table(rs.to_dict("records"))

    st.subheader("Export")
    out = settings().export_dir
    c1, c2, c3 = st.columns(3)
    if c1.button("Build CSV exports"):
        paths = an.export_csv(frames, out, st_dt, en_dt, cid)
        for p in paths:
            st.download_button(p.name, p.read_bytes(), file_name=p.name, key=p.name)
    if c2.button("Build HTML report"):
        p = an.export_html(frames, out, start=st_dt, end=en_dt, candidate_id=cid)
        st.download_button(p.name, p.read_bytes(), file_name=p.name, mime="text/html", key=p.name)
    if c3.button("Build PDF report"):
        p = an.export_pdf(frames, out, st_dt, en_dt, cid)
        st.download_button(p.name, p.read_bytes(), file_name=p.name, mime="application/pdf", key=p.name)
