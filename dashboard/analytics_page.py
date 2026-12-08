"""Filterable analytics dashboard with CSV, HTML and PDF exports."""
from __future__ import annotations

from datetime import datetime, time

import plotly.express as px
import streamlit as st

from backend import repositories as repo
from dashboard.common import db, df_table, kcards, page_header, settings
from services import analytics as an
from services import analytics_extra as ax
from services import exports
from services.analytics import compute_metrics

PLOT = {
    "template": "outreach",
    "paper_bgcolor": "rgba(0,0,0,0)",
    "plot_bgcolor": "rgba(0,0,0,0)",
    "colorway": ["#8b7cf6", "#4cc9f0", "#5be3a1", "#ffcf6b"],
}


def _candidate_options(candidates):
    labels = {"All candidates": None}
    for candidate in candidates:
        label = f"{candidate.full_name} · {str(candidate.id)[:8]}"
        labels[label] = candidate.id
    return labels


def _download_exports(frames, start_dt, end_dt, candidate_id) -> None:
    cfg = settings()
    c1, c2, c3 = st.columns(3)
    if c1.button("Prepare CSV exports", use_container_width=True):
        try:
            paths = an.export_csv(frames, cfg.export_dir, start_dt, end_dt, candidate_id)
            for path in paths:
                st.download_button(
                    f"Download {path.name}", path.read_bytes(), file_name=path.name,
                    mime="text/csv", key=f"csv_{path.name}",
                )
        except Exception as exc:  # noqa: BLE001
            st.error(f"CSV export failed: {exc}")
    if c2.button("Prepare HTML report", use_container_width=True):
        try:
            path = an.export_html(frames, cfg.export_dir, start=start_dt, end=end_dt, candidate_id=candidate_id)
            st.download_button("Download HTML report", path.read_bytes(), file_name=path.name,
                               mime="text/html", key=f"html_{path.name}")
        except Exception as exc:  # noqa: BLE001
            st.error(f"HTML export failed: {exc}")
    if c3.button("Prepare PDF report", use_container_width=True):
        try:
            path = an.export_pdf(frames, cfg.export_dir, start_dt, end_dt, candidate_id)
            st.download_button("Download PDF report", path.read_bytes(), file_name=path.name,
                               mime="application/pdf", key=f"pdf_{path.name}")
        except Exception as exc:  # noqa: BLE001
            st.error(f"PDF export failed: {exc}")


def _fig(fig, key):
    fig.update_layout(**PLOT, height=340, margin={"l": 10, "r": 10, "t": 40, "b": 10}, legend={"orientation": "h"})
    st.plotly_chart(fig, use_container_width=True, key=key,
                    config={"displaylogo": False, "toImageButtonOptions": {"format": "png", "filename": key}})


def _opts(values):
    return ["All"] + sorted({v for v in values if isinstance(v, str) and v})


def render() -> None:
    page_header("Analytics", "Database-backed outreach analytics. Every chart and table follows the filters below")
    try:
        with db() as session:
            frames = an.load_frames(session)
            candidates = repo.list_candidates(session)
    except Exception as exc:  # noqa: BLE001
        st.error("Analytics data could not be loaded.")
        st.caption(str(exc))
        return

    if st.session_state.pop("an_clear", False):
        for k in [k for k in st.session_state if k.startswith("an_f_")]:
            del st.session_state[k]
    jobs = ax.apply_filters(frames)["jobs"]
    with st.expander("Filters", expanded=True):
        r1 = st.columns(4)
        start = r1[0].date_input("From date", value=None, key="an_f_start")
        end = r1[1].date_input("To date", value=None, key="an_f_end")
        options = _candidate_options(candidates)
        candidate_id = options[r1[2].selectbox("Candidate", list(options), key="an_f_cand")]
        mode_label = r1[3].selectbox("Test / live", ["Live only (production)", "Test only", "All"], key="an_f_mode")
        r2 = st.columns(4)
        role = r2[0].selectbox("Job role", _opts(jobs.get("role", [])), key="an_f_role")
        company = r2[1].selectbox("Company", _opts(jobs["company"]), key="an_f_company")
        rec_df = frames["recruiters"]
        rec_map = {"All": None, **{f"{r.name or r.email} ({r.email})": r.id for r in rec_df.itertuples()}}
        recruiter_id = rec_map[r2[2].selectbox("Recruiter", list(rec_map), key="an_f_rec")]
        status = r2[3].selectbox("Outreach status", ["All", "draft", "approved", "sent", "replied", "failed", "closed", "unsubscribed"], key="an_f_status")
        r3 = st.columns(3)
        emp = r3[0].selectbox("Employment type", _opts(jobs["employment_type"]), key="an_f_emp")
        con = r3[1].selectbox("Contract type", _opts(jobs["contract_type"]), key="an_f_con")
        src = r3[2].selectbox("Source", _opts(jobs["source"]), key="an_f_src")
        if st.button("Clear filters", key="an_clear_btn"):
            st.session_state["an_clear"] = True
            st.rerun()

    if start and end and start > end:
        st.error("The start date must be on or before the end date.")
        return
    mode = {"Live only (production)": "live", "Test only": "test", "All": "all"}[mode_label]
    none = lambda v: None if v == "All" else v
    start_dt = datetime.combine(start, time.min) if start else None
    end_dt = datetime.combine(end, time.max) if end else None
    f = ax.apply_filters(frames, start=start_dt, end=end_dt, candidate_id=candidate_id, role=none(role), company=none(company),
                         recruiter_id=recruiter_id, employment_type=none(emp), contract_type=none(con), source=none(src),
                         status=none(status), mode=mode)
    metrics = compute_metrics(f, None, None, None)
    kcards([("Candidates", metrics["total_candidates"]), ("Opportunities", metrics["total_opportunities"]),
            ("Recruiters", metrics["total_recruiters"]), ("Drafts", metrics["drafts"]), ("Emails sent", metrics["emails_sent"]),
            ("Replies", metrics["replies"]), ("Follow-ups", metrics["followups_sent"]), ("Failed", metrics["failed"]),
            ("Reply rate", f"{metrics['reply_rate']}%"), ("Conversion", f"{metrics['conversion_rate']}%")])
    st.caption(f"Reply rate = {metrics['replies']} unique replied initial outreach / {metrics['emails_sent']} eligible real initial emails sent "
               "(test-mode sends excluded from production metrics). Conversion = contacted opportunities with a reply / contacted opportunities.")
    if mode != "live":
        st.warning("Test sends are excluded from reply/conversion rates even in this view; switch to 'Live only' for production metrics.")

    monthly = an.monthly_performance(f)
    cand_df, roles_df = an.candidate_stats(f), ax.role_stats(f)
    src_df, status_df = ax.source_stats(f), ax.status_distribution(f)
    rt_df, rt_table = ax.response_times(f), ax.recruiter_response_table(f)
    fu_df, qual_df, funnel_df = ax.followup_performance(f), ax.qualification_analysis(f), ax.funnel_counts(f)
    fails = f["messages"][(f["messages"]["status"] == "failed")]

    t1, t2, t3, t4 = st.tabs(["Trends", "Pipeline & quality", "People & sources", "Tables"])
    with t1:
        freq_label = st.radio("Reply-rate view", ["Daily", "Weekly", "Monthly"], horizontal=True, index=2, key="an_freq")
        freq = {"Daily": "D", "Weekly": "W", "Monthly": "M"}[freq_label]
        tr = ax.trend(f, "M")
        c1, c2 = st.columns(2)
        with c1:
            if tr.empty:
                st.info("No outreach in this selection.")
            else:
                _fig(px.bar(tr, x="period", y=["sent", "replies", "followups", "failed"], barmode="group", title="Monthly outreach trend"), "monthly_trend")
        with c2:
            tr2 = ax.trend(f, freq)
            if tr2.empty:
                st.info("No data for the reply-rate view.")
            else:
                _fig(px.line(tr2, x="period", y="reply_rate", markers=True, title=f"Reply rate over time ({freq_label.lower()}, %)"), "reply_rate_time")
        c3, c4 = st.columns(2)
        with c3:
            if not fu_df.empty and fu_df["outreach"].sum():
                _fig(px.bar(fu_df, x="group", y="reply_rate", text="outreach", title="Follow-up performance (reply %, label = outreach count)"), "followup_perf")
            else:
                st.info("No sent outreach for follow-up comparison.")
        with c4:
            if rt_df.empty:
                st.info("No replies with timestamps yet.")
            else:
                _fig(px.histogram(rt_df, x="hours_to_reply", nbins=20, title="Recruiter response time (hours)"), "response_time")
    with t2:
        c1, c2 = st.columns(2)
        with c1:
            if funnel_df["count"].sum():
                import plotly.graph_objects as go
                fig = go.Figure(go.Funnel(y=funnel_df["stage"], x=funnel_df["count"], textinfo="value+percent initial"))
                fig.update_layout(title="Pipeline funnel")
                _fig(fig, "funnel")
            else:
                st.info("No pipeline data yet.")
        with c2:
            if status_df.empty:
                st.info("No outreach records for these filters.")
            else:
                _fig(px.pie(status_df, names="status", values="count", hole=0.5, title="Outreach status distribution"), "status_dist")
        if qual_df.empty:
            st.info("No job opportunities yet.")
        else:
            _fig(px.bar(qual_df, x="status", y="count", title="Job qualification analysis (opportunity status)"), "qualification")
    with t3:
        c1, c2 = st.columns(2)
        with c1:
            if roles_df.empty:
                st.info("No role data for these filters.")
            else:
                _fig(px.bar(roles_df, x="role", y="reply_rate", hover_data=["sent", "replies"], title="Reply rate by role (%)"), "role_rate")
        with c2:
            if src_df.empty:
                st.info("No source data for these filters.")
            else:
                _fig(px.bar(src_df, x="source", y=["sent", "replies"], barmode="group", title="Source performance"), "source_perf")
        if cand_df.empty:
            st.info("No candidates.")
        else:
            _fig(px.bar(cand_df, x="candidate", y=["sent", "replies"], barmode="group", title="Candidate performance"), "cand_perf")
    with t4:
        st.markdown("**Candidate performance**"); df_table(cand_df.to_dict("records"), "No candidate activity.")
        st.markdown("**Role performance**"); df_table(roles_df.to_dict("records"), "No role activity.")
        st.markdown("**Recruiter response details**"); df_table(rt_table.to_dict("records"), "No replies yet.")
        st.markdown("**Monthly data**"); df_table(monthly.to_dict("records"), "No monthly data.")
        st.markdown("**Failed outreach**")
        df_table(fails[["outreach_id", "kind", "created_at"]].astype(str).to_dict("records"), "No failed emails.")

    st.divider()
    st.subheader("Export filtered data")
    cfg = settings()
    sheets = ax.workbook_sheets(f, metrics)
    e1, e2, e3, e4 = st.columns(4)
    e1.download_button("⬇ Export CSV (summary)", exports.rows_to_csv(sheets["Summary"]), "analytics_summary.csv", "text/csv", key="dl_csv")
    e2.download_button("⬇ Export Excel", exports.sheets_to_xlsx(sheets), "analytics_report.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="dl_xlsx")
    e3.download_button("⬇ Export HTML dashboard", an.render_html_report(f, None, None, None).encode("utf-8"),
                       "analytics_dashboard.html", "text/html", key="dl_html")
    try:
        pdf_path = an.export_pdf(f, cfg.export_dir)
        e4.download_button("⬇ Download Report (PDF)", pdf_path.read_bytes(), pdf_path.name, "application/pdf", key="dl_pdf")
    except Exception as exc:  # noqa: BLE001
        e4.warning(f"PDF unavailable: {exc}")
