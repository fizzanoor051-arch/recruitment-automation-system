"""Qualify & review tab: run the saved strict filters on stored jobs, show reasons, approve/reject, export."""
from __future__ import annotations

from types import SimpleNamespace

import streamlit as st
from sqlalchemy import select

from backend import models as m
from backend import repositories as repo
from dashboard.common import db, df_table, friendly_error
from services import app_settings as aps
from services import exports
from services.job_filter_explain import evaluate_job, filters_from_settings
from services.job_matcher import match_candidate_to_job

STATUS_ORDER = ["all", "new", "qualified", "filtered_out", "approved", "rejected"]


def _as_job(job: m.JobOpportunity) -> SimpleNamespace:
    return SimpleNamespace(title=job.title, company=job.company, description=job.description, location=job.location,
                           employment_type=job.employment_type, contract_type=job.contract_type,
                           required_skills=job.required_skills or [], experience_required=job.experience_required,
                           date_posted=job.date_posted, recruiter_email=job.recruiter.email if job.recruiter else "")


def render_review() -> None:
    st.subheader("Qualify & review")
    values = aps.load()
    flt = filters_from_settings(values)
    st.caption("Filters come from Settings → Job filters: "
               f"USA only={flt.usa_only}, C2C only={flt.c2c_only}, contract only={flt.contract_only}, last 24h={bool(flt.posted_within_hours)}, "
               f"recruiter email required={flt.require_recruiter_email}, excluded keywords={len(flt.exclude_keywords)}. "
               "Bench-marketing posts are always rejected. A missing publication date is never treated as recent.")

    with db() as s:
        jobs = list(s.scalars(select(m.JobOpportunity).order_by(m.JobOpportunity.date_discovered.desc()).limit(1000)))
        candidates = repo.list_candidates(s, "active")
        c1, c2, c3 = st.columns([1, 1, 2])
        status = c1.selectbox("Status", STATUS_ORDER, key="jr_status")
        cand_map = {"(none)": None, **{f"{c.full_name} ({c.id[:6]})": c for c in candidates}}
        cand = cand_map[c2.selectbox("Match against", list(cand_map), key="jr_cand")]
        q = c3.text_input("Search", key="jr_q").strip().casefold()
        shown = [j for j in jobs if (status == "all" or j.status == status)
                 and (not q or q in f"{j.title} {j.company} {j.location}".casefold())]

        a, b = st.columns([1, 3])
        if a.button("▶ Run Filters on all stored jobs", type="primary", key="jr_run", disabled=not jobs):
            passed = failed = 0
            for j in jobs:
                ok, reasons = evaluate_job(_as_job(j), flt)
                repo.record_job_filter_result(s, j.id, ok, reasons)
                passed += ok
                failed += (not ok)
            st.success(f"Filters applied: {passed} qualified, {failed} filtered out. Manually approved/rejected jobs keep their decision.")
            st.rerun()
        b.caption(f"{len(shown)} of {len(jobs)} stored jobs shown.")

        rows = []
        for j in shown:
            rows.append({"Title": j.title, "Company": j.company, "Location": j.location,
                         "Type": j.employment_type or j.contract_type, "Posted": f"{j.date_posted:%Y-%m-%d %H:%M}" if j.date_posted else "unknown",
                         "Source": j.source, "Status": j.status, "Recruiter": j.recruiter.email if j.recruiter else "", "URL": j.url})
        df_table(rows, "No jobs for this view. Add or import jobs first.")
        st.download_button("⬇ Export results (CSV)", exports.rows_to_csv(rows), "job_results.csv", "text/csv",
                           key="jr_export", disabled=not rows)

        if not shown:
            return
        labels = {f"{j.title} @ {j.company or '?'} [{j.id[:6]}] - {j.status}": j for j in shown}
        job = labels[st.selectbox("Select a job", list(labels), key="jr_pick")]
        st.markdown(f"**{job.title}** · {job.company or 'unknown company'} · status `{job.status}`")

        r1, r2, r3, r4 = st.columns(4)
        if job.url:
            r1.link_button("Open source", job.url)
        else:
            r1.caption("No source URL stored")
        show_reasons = r2.toggle("View filter reasons", key=f"jr_rs{job.id}")
        if r3.button("✅ Approve", key=f"jr_ap{job.id}", disabled=job.status == "approved"):
            repo.decide_job(s, job.id, True)
            st.rerun()
        reason = st.text_input("Rejection reason", key=f"jr_rr{job.id}", placeholder="Required to reject")
        if r4.button("⛔ Reject", key=f"jr_rj{job.id}", disabled=job.status == "rejected"):
            try:
                repo.decide_job(s, job.id, False, reason)
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))

        if show_reasons:
            ok, reasons = evaluate_job(_as_job(job), flt)
            (st.success if ok else st.error)("Passes all active filters" if ok else "Fails the active filters")
            for r in reasons:
                st.markdown(f"- {r}")
            last = repo.latest_job_filter_result(s, job.id)
            if last:
                st.caption(f"Last saved filter run: {last['when']:%Y-%m-%d %H:%M} UTC ({'passed' if last.get('passed') else 'failed'}). "
                           "The list above is evaluated live against the current settings.")

        if st.button("Calculate match", key=f"jr_m{job.id}", disabled=cand is None,
                     help=None if cand else "Choose a candidate in 'Match against'"):
            try:
                res = match_candidate_to_job(cand, job)
                st.metric("Match score", f"{res.score}/100", help="Estimate from verified candidate skills; not a hiring prediction.")
                st.write(f"**{res.recommendation}**")
                cA, cB = st.columns(2)
                cA.success("Matched: " + (", ".join(res.matched_skills) or "none"))
                cB.warning("Missing: " + (", ".join(res.missing_skills) or "none"))
                df_table([{"Factor": k, "Points": v} for k, v in res.breakdown.items()])
                for r in res.reasons:
                    st.caption(r)
            except Exception as exc:  # noqa: BLE001
                st.error(friendly_error(exc))
