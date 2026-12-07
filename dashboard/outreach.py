"""Human-reviewed email outreach dashboard: draft, approve, test/send and history."""
from __future__ import annotations

from datetime import datetime

import streamlit as st
from sqlalchemy import select

from backend import models as m
from backend import repositories as repo
from dashboard.common import db, df_table, friendly_error, gmail_client, page_header, settings
from integrations.gmail_client import GmailError
from services.email_generator import check_email_claims, generate_initial_email
from services.gmail_sender import send_message
from services.followup_rules import display_status
from services.job_matcher import match_candidate_to_job


def _send_button(session, message: m.EmailMessage, cfg, key_suffix: str) -> None:
    """Render an explicit confirmation gate before invoking Gmail."""
    if not message.approved:
        st.warning("Approval is required before sending.")
        return
    confirm = st.checkbox(
        "I reviewed the recipient, subject, body and attachment and authorize this send.",
        key=f"send_confirm_{message.id}_{key_suffix}",
    )
    if st.button("Send approved email", type="primary", disabled=not confirm,
                  key=f"send_btn_{message.id}_{key_suffix}"):
        try:
            result = send_message(session, gmail_client(), message.id, cfg)
            if result.ok:
                st.success(result.message)
                if result.recipient:
                    st.caption(f"Recipient used: {result.recipient}")
            else:
                st.error(result.message)
        except (PermissionError, GmailError, ValueError) as exc:
            st.error(friendly_error(exc))
        except Exception as exc:  # noqa: BLE001
            st.error(friendly_error(exc))


def _render_new_draft(cfg) -> None:
    with db() as session:
        candidates = repo.list_candidates(session, "active")
        jobs = list(session.scalars(select(m.JobOpportunity).order_by(m.JobOpportunity.date_discovered.desc()).limit(500)))
        recruiters = list(session.scalars(select(m.Recruiter).where(m.Recruiter.unsubscribed.is_(False))
                                          .order_by(m.Recruiter.company, m.Recruiter.name)))
        if not candidates or not jobs or not recruiters:
            st.info("Add at least one active candidate, job opportunity and subscribed recruiter first.")
            return

        candidate_labels = [f"{c.full_name} — {c.email}" for c in candidates]
        candidate = candidates[candidate_labels.index(st.selectbox("Candidate", candidate_labels, key="outreach_candidate"))]
        job_labels = [f"{j.title} @ {j.company or 'Company not specified'} — {j.location}" for j in jobs]
        job = jobs[job_labels.index(st.selectbox("Job opportunity", job_labels, key="outreach_job"))]
        recruiter_labels = [f"{r.name or 'Name not provided'} <{r.email}> — {r.company or 'Company not specified'}"
                            for r in recruiters]
        default_index = next((i for i, r in enumerate(recruiters) if job.recruiter_id == r.id), 0)
        recruiter = recruiters[recruiter_labels.index(
            st.selectbox("Recruiter", recruiter_labels, index=default_index, key="outreach_recruiter"))]

        match = match_candidate_to_job(candidate, job)
        st.metric("Candidate/job match", f"{match.score}/100", match.recommendation)
        st.caption("Matched skills: " + (", ".join(match.matched_skills) or "None identified"))
        st.caption("Missing skills: " + (", ".join(match.missing_skills) or "None identified"))

        customizations = list(session.scalars(
            select(m.ResumeCustomization).join(m.Resume)
            .where(m.Resume.candidate_id == candidate.id, m.ResumeCustomization.job_id == job.id)
            .order_by(m.ResumeCustomization.created_at.desc())
        ))
        choices = ["No attachment"] + [
            f"{item.customizer_used} — {'Approved' if item.approved else 'Not approved'} — {item.created_at:%Y-%m-%d %H:%M}"
            for item in customizations
        ]
        selected = st.selectbox("Resume attachment", choices, key="outreach_resume")
        customization = customizations[choices.index(selected)-1] if selected != "No attachment" else None
        if customization and not customization.approved:
            st.warning("This resume has not been approved. Sending will remain blocked until it is approved.")

        if repo.outreach_exists(session, candidate.id, recruiter.id, job.id):
            st.error("An outreach record already exists for this candidate, recruiter and job.")
            return

        state_key = f"draft_{candidate.id}_{recruiter.id}_{job.id}"
        if st.button("Generate personalized draft", key=f"generate_{state_key}"):
            draft = generate_initial_email(candidate, recruiter, job)
            st.session_state[f"{state_key}_subject"] = draft.subject
            st.session_state[f"{state_key}_body"] = draft.body
        if f"{state_key}_body" in st.session_state:
            subject = st.text_input("Email subject", key=f"{state_key}_subject", max_chars=500)
            body = st.text_area("Email body — review and edit before saving", key=f"{state_key}_body", height=300)
            claims = check_email_claims(body, candidate)
            if claims:
                for claim in claims:
                    st.warning(claim + " — remove this unverified skill claim before approval.")
            if st.button("Save as draft", type="primary", key=f"save_{state_key}"):
                if not subject.strip() or not body.strip():
                    st.error("Subject and body are required.")
                elif claims:
                    st.error("Draft cannot be saved for outreach while it contains unverified skill claims.")
                else:
                    try:
                        record, message = repo.create_outreach_draft(
                            session, candidate.id, recruiter.id, job.id,
                            subject.strip(), body.strip(),
                            customization.id if customization else None,
                            match.score,
                        )
                        st.success(f"Draft saved for review. Message reference: {message.id[:8]}")
                        st.session_state.pop(f"{state_key}_body", None)
                        st.session_state.pop(f"{state_key}_subject", None)
                    except Exception as exc:  # noqa: BLE001
                        st.error(friendly_error(exc))


def _render_review_queue(cfg) -> None:
    with db() as session:
        messages = list(session.scalars(
            select(m.EmailMessage)
            .where(m.EmailMessage.direction == "outbound",
                   m.EmailMessage.status.in_(["draft", "failed"]))
            .order_by(m.EmailMessage.created_at.asc())
        ))
        if not messages:
            st.info("No pending messages. New drafts will appear here.")
            return
        for message in messages:
            outreach = message.outreach
            recipient = outreach.recruiter.email if outreach and outreach.recruiter else message.to_address
            candidate_name = outreach.candidate.full_name if outreach and outreach.candidate else "Unknown candidate"
            job_title = outreach.job.title if outreach and outreach.job else "No linked job"
            label = f"{candidate_name} → {recipient} | {job_title} | {message.kind} | {message.status}"
            with st.expander(label, expanded=message.status == "failed"):
                if message.error:
                    st.error(message.error)
                if outreach.recruiter.unsubscribed:
                    st.error("This recruiter has unsubscribed. Sending is disabled.")
                    continue
                subject = st.text_input("Subject", value=message.subject, key=f"review_subject_{message.id}")
                body = st.text_area("Body", value=message.body, height=240, key=f"review_body_{message.id}")
                issues = check_email_claims(body, outreach.candidate)
                for issue in issues:
                    st.warning(issue)
                left, right = st.columns(2)
                if left.button("Save edits and approve", key=f"approve_{message.id}", disabled=bool(issues)):
                    try:
                        repo.approve_message(session, message.id, subject.strip(), body.strip())
                        st.success("Message approved. Review the recipient and confirm before sending.")
                        st.rerun()
                    except Exception as exc:  # noqa: BLE001
                        st.error(friendly_error(exc))
                if right.button("Save edits only", key=f"save_edits_{message.id}"):
                    message.subject, message.body = subject.strip(), body.strip()
                    message.approved = False
                    message.approved_at = None
                    st.success("Edits saved. Approval is required again.")
                    st.rerun()
                st.caption(f"To: {recipient} | Candidate: {candidate_name} | Job: {job_title}")
                _send_button(session, message, cfg, "queue")


def _render_history(cfg) -> None:
    with db() as session:
        records = list(session.scalars(
            select(m.OutreachRecord).order_by(m.OutreachRecord.created_at.desc()).limit(500)
        ))
        rows = []
        for outreach in records:
            rows.append({
                "Candidate": outreach.candidate.full_name if outreach.candidate else "",
                "Recruiter": outreach.recruiter.email if outreach.recruiter else "",
                "Company": outreach.recruiter.company if outreach.recruiter else "",
                "Job": outreach.job.title if outreach.job else "",
                "Status": display_status(outreach, datetime.utcnow(), cfg.followup_wait_days),
                "Match": outreach.match_score,
                "Sent at": outreach.sent_at,
                "Replied at": outreach.replied_at,
                "Messages": len(outreach.messages),
            })
        df_table(rows, "No outreach history yet.")
        st.caption(
            "'Sent' means Gmail accepted the message. Gmail API does not confirm inbox delivery. "
            "Test-mode messages are routed to the configured test address and do not count as real recruiter outreach."
        )
        if records:
            options = {
                f"{r.candidate.full_name} → {r.recruiter.email} ({r.created_at:%Y-%m-%d})": r
                for r in records
            }
            chosen = st.selectbox("View conversation", list(options), key="history_conversation")
            record = options[chosen]
            for item in sorted(record.messages, key=lambda x: x.created_at or datetime.min):
                with st.container(border=True):
                    st.markdown(f"**{item.direction.title()} · {item.kind} · {item.status}**")
                    st.caption(f"Subject: {item.subject} | To: {item.to_address or '—'} | From: {item.from_address or '—'}")
                    st.write(item.body)
                    if item.test_mode:
                        st.info("Test-mode message")
                    if item.error:
                        st.error(item.error)


def render() -> None:
    page_header(
        "Email Outreach",
        "Generate drafts, review every detail, approve explicitly, then send. No automatic sending.",
    )
    cfg = settings()
    if cfg.email_test_mode:
        st.warning(
            f"TEST MODE ON — all messages are redirected to: "
            f"{cfg.email_test_address or '(not configured; sending is blocked)'}"
        )
    else:
        st.error("TEST MODE OFF — approved messages can reach real recruiters. Check every recipient before sending.")

    new_tab, queue_tab, history_tab = st.tabs(["New draft", "Review & send", "Communication history"])
    with new_tab:
        _render_new_draft(cfg)
    with queue_tab:
        _render_review_queue(cfg)
    with history_tab:
        _render_history(cfg)


__all__ = ["render"]
