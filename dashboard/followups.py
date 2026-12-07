import streamlit as st
from sqlalchemy import select

from backend import models as m
from backend import repositories as repo
from dashboard.common import db, df_table, friendly_error, gmail_client, page_header, settings
from integrations.gmail_client import GmailError
from services.followup_sender import draft_followup, find_due_followups, send_followup
from services.imap_reply_detector import sync_gmail, sync_imap


def render() -> None:
    page_header("Follow-ups", "Eligible after the waiting period with no reply, no unsubscribe and no earlier follow-up")
    cfg = settings()
    st.caption(f"Waiting period: {cfg.followup_wait_days} days (change in Settings). Every follow-up needs your approval.")
    with db() as s:
        due = find_due_followups(s, wait_days=cfg.followup_wait_days)
        st.subheader(f"Due now ({len(due)})")
        for o, due_at in due:
            with st.expander(f"{o.candidate.full_name} -> {o.recruiter.email} | {o.job.title if o.job else ''} | due {due_at:%Y-%m-%d}"):
                if st.button("Draft follow-up", key=f"df{o.id}"):
                    try:
                        draft_followup(s, o.id)
                        st.rerun()
                    except Exception as exc:  # noqa: BLE001
                        st.error(friendly_error(exc))
        st.subheader("Follow-up drafts")
        drafts = list(s.scalars(select(m.EmailMessage).where(m.EmailMessage.kind == "followup", m.EmailMessage.status.in_(["draft", "failed"]))))
        if not drafts:
            st.info("No follow-up drafts.")
        for msg in drafts:
            with st.expander(f"{msg.outreach.candidate.full_name} -> {msg.to_address} | {'approved' if msg.approved else 'needs approval'}"):
                if msg.error:
                    st.error(msg.error)
                subj = st.text_input("Subject", msg.subject, key=f"fs{msg.id}")
                body = st.text_area("Body", msg.body, height=200, key=f"fb{msg.id}")
                c1, c2 = st.columns(2)
                if c1.button("Approve", key=f"fa{msg.id}"):
                    repo.approve_message(s, msg.id, subj, body)
                    st.rerun()
                if c2.button("Send follow-up (threaded)", key=f"fsnd{msg.id}", type="primary", disabled=not msg.approved):
                    try:
                        res = send_followup(s, gmail_client(), msg.id, cfg)
                        (st.success if res.ok else st.error)(res.message)
                    except (PermissionError, GmailError) as exc:
                        st.error(str(exc))


def render_replies() -> None:
    page_header("Reply Management", "Read-only inbox synchronisation matched to your outreach")
    cfg = settings()
    c1, c2, c3 = st.columns(3)
    days = c3.number_input("Look back (days)", 1, 120, 30)
    with db() as s:
        if c1.button("Sync via Gmail API", type="primary"):
            try:
                r = sync_gmail(s, gmail_client(), int(days))
                st.success(f"Checked {r.checked}: {r.replies} new reply(ies), {r.bounces} bounce(s), {r.unsubscribes} unsubscribe(s), {r.delivered} delivery confirmation(s).")
                for e in r.errors:
                    st.warning(e)
            except GmailError as exc:
                st.error(str(exc))
        if c2.button("Sync via IMAP (read-only)"):
            try:
                r = sync_imap(s, cfg, int(days))
                st.success(f"Checked {r.checked}: {r.replies} new reply(ies), {r.bounces} bounce(s).")
            except Exception as exc:  # noqa: BLE001
                st.error(friendly_error(exc) if isinstance(exc, ValueError) else "IMAP sync failed. Check host/credentials.")
        rows = []
        for o in s.scalars(select(m.OutreachRecord).where(m.OutreachRecord.status.in_(["replied", "unsubscribed", "closed", "failed"]))):
            rows.append({"Candidate": o.candidate.full_name, "Recruiter": o.recruiter.email, "Job": o.job.title if o.job else "",
                         "Status": o.status, "Replied": o.replied_at})
        st.caption("Statuses: sent, delivered (only when verifiable, e.g. an auto-reply arrived), replied, follow_up_due (derived), failed (bounce), unsubscribed, closed.")
        df_table(rows, "No replies recorded yet.")
        st.subheader("Reply messages")
        inbound = list(s.scalars(select(m.EmailMessage).where(m.EmailMessage.direction == "inbound").order_by(m.EmailMessage.sent_at.desc()).limit(50)))
        for msg in inbound:
            with st.expander(f"{msg.from_address} - {msg.subject} ({msg.sent_at:%Y-%m-%d})" if msg.sent_at else msg.subject):
                st.write(msg.body or "(snippet unavailable)")
                if st.button("Close this outreach", key=f"cl{msg.id}"):
                    repo.close_outreach(s, msg.outreach_id)
                    st.rerun()
