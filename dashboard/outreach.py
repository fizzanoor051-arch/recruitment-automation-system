from datetime import datetime

import streamlit as st
from sqlalchemy import select

from backend import models as m
from backend import repositories as repo
from dashboard.common import STATUS_KIND, badge, db, df_table, friendly_error, gmail_client, page_header, settings
from integrations.gmail_client import GmailError
from services.email_generator import check_email_claims, generate_initial_email
from services.gmail_sender import send_message
from services.followup_rules import display_status
from services.job_matcher import match_candidate_to_job


def render() -> None:
    page_header("Email Outreach", "Draft, review, approve, then send - nothing is ever sent automatically")
    cfg = settings()
    if cfg.email_test_mode:
        st.warning(f"TEST MODE ON - emails are redirected to: {cfg.email_test_address or '(not configured!)'}")
    else:
        st.error("TEST MODE OFF - approved emails go to real recruiters.")
    t_new, t_queue, t_hist = st.tabs(["New draft", "Review & send", "Communication history"])

    with t_new:
        with db() as s:
            cands, jobs = repo.list_candidates(s, "active"), list(s.scalars(select(m.JobOpportunity).limit(300)))
            recs = list(s.scalars(select(m.Recruiter).where(m.Recruiter.unsubscribed.is_(False))))
            if not (cands and jobs and recs):
                st.info("Add at least one candidate, job and recruiter first.")
            else:
                cand = cands[[c.full_name for c in cands].index(st.selectbox("Candidate", [c.full_name for c in cands]))]
                jl = [f"{j.title} @ {j.company}" for j in jobs]
                job = jobs[jl.index(st.selectbox("Job", jl))]
                rl = [f"{r.name or r.email} <{r.email}>" for r in recs]
                default = next((i for i, r in enumerate(recs) if job.recruiter_id == r.id), 0)
                rec = recs[rl.index(st.selectbox("Recruiter", rl, index=default))]
                match = match_candidate_to_job(cand, job)
                st.markdown(f"**Match: {match.score}/100 - {match.recommendation}** | Missing: {', '.join(match.missing_skills) or 'none'}")
                custs = list(s.scalars(select(m.ResumeCustomization).join(m.Resume).where(
                    m.Resume.candidate_id == cand.id, m.ResumeCustomization.job_id == job.id)))
                copts = {"(no attachment)": None, **{f"{c.customizer_used} - {'approved' if c.approved else 'NOT approved'} - {c.created_at:%m-%d %H:%M}": c for c in custs}}
                cust = copts[st.selectbox("Attach customized resume", list(copts))]
                if cust and not cust.approved:
                    st.warning("This resume is not approved yet; sending will be blocked until you approve it in Resume Studio.")
                if repo.outreach_exists(s, cand.id, rec.id, job.id):
                    st.error("Outreach for this candidate / recruiter / job already exists (duplicate prevention).")
                else:
                    key = f"{cand.id}{job.id}{rec.id}"
                    if st.button("Generate draft"):
                        d = generate_initial_email(cand, rec, job)
                        st.session_state[f"subj{key}"], st.session_state[f"body{key}"] = d.subject, d.body
                    if f"body{key}" in st.session_state:
                        subj = st.text_input("Subject", key=f"subj{key}")
                        body = st.text_area("Body (edit freely)", key=f"body{key}", height=300)
                        for p in check_email_claims(body, cand):
                            st.warning(p + " - remove it, sending will be blocked.")
                        if st.button("Save draft", type="primary"):
                            try:
                                repo.create_outreach_draft(s, cand.id, rec.id, job.id, subj, body, cust.id if cust else None, match.score)
                                st.success("Draft saved. Review and approve it in 'Review & send'.")
                            except Exception as exc:  # noqa: BLE001
                                st.error(friendly_error(exc))

    with t_queue:
        with db() as s:
            msgs = list(s.scalars(select(m.EmailMessage).where(m.EmailMessage.direction == "outbound", m.EmailMessage.kind == "initial",
                                                               m.EmailMessage.status.in_(["draft", "failed"])).order_by(m.EmailMessage.created_at.desc())))
            if not msgs:
                st.info("No drafts waiting.")
            for msg in msgs:
                o = msg.outreach
                with st.expander(f"{o.candidate.full_name} -> {o.recruiter.email} | {o.job.title if o.job else ''} | "
                                 f"{'approved' if msg.approved else 'needs approval'}{' | FAILED' if msg.status == 'failed' else ''}"):
                    if msg.error:
                        st.error(msg.error)
                    subj = st.text_input("Subject", msg.subject, key=f"s{msg.id}")
                    body = st.text_area("Body", msg.body, height=240, key=f"b{msg.id}")
                    c1, c2 = st.columns(2)
                    if c1.button("Approve (saves edits)", key=f"a{msg.id}"):
                        repo.approve_message(s, msg.id, subj, body)
                        st.rerun()
                    if c2.button("Send now", key=f"snd{msg.id}", type="primary", disabled=not msg.approved):
                        try:
                            res = send_message(s, gmail_client(), msg.id, cfg)
                            (st.success if res.ok else st.error)(res.message)
                        except (PermissionError, GmailError) as exc:
                            st.error(str(exc))
    with t_hist:
        with db() as s:
            rows = []
            for o in s.scalars(select(m.OutreachRecord).order_by(m.OutreachRecord.created_at.desc()).limit(300)):
                rows.append({"Candidate": o.candidate.full_name, "Recruiter": o.recruiter.email, "Job": o.job.title if o.job else "",
                             "Status": display_status(o, datetime.utcnow(), cfg.followup_wait_days), "Score": o.match_score, "Sent": o.sent_at, "Replied": o.replied_at,
                             "Messages": len(o.messages)})
            df_table(rows, "No outreach yet.")
            st.caption("'Sent' means Gmail accepted the message. Delivery to the recipient cannot be confirmed by the Gmail API; a bounce marks it Failed and a reply proves delivery.")
