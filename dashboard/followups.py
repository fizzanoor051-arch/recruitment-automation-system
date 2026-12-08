"""Follow-ups and Reply Management pages."""
from __future__ import annotations

import dataclasses
from datetime import UTC, datetime

import streamlit as st
from sqlalchemy import select

from backend import models as m
from backend import repositories as repo
from dashboard.common import (
    ai_manager,
    db,
    df_table,
    friendly_error,
    gmail_client,
    page_header,
    settings,
)
from integrations.gmail_client import GmailError
from services.followup_rules import is_followup_eligible, next_followup_due_date
from services.followup_sender import draft_followup, find_due_followups, send_followup
from services.imap_reply_detector import sync_gmail, sync_imap

GMAIL_THREAD_URL = "https://mail.google.com/mail/u/0/#all/{}"


def _label(o) -> str:
    return f"{o.candidate.full_name} → {o.recruiter.email} | {o.job.title if o.job else '(no job)'}"


def _thread_preview(o) -> None:
    for msg in sorted(o.messages, key=lambda x: x.sent_at or x.created_at):
        who = "Candidate" if msg.direction == "outbound" else "Recruiter"
        when = (msg.sent_at or msg.created_at)
        st.markdown(f"**{who} · {msg.kind} · {msg.status}** · {when:%Y-%m-%d %H:%M}" + (" · test mode" if msg.test_mode else ""))
        st.caption(f"Subject: {msg.subject}")
        st.text(msg.body[:1500] if msg.body else "(empty)")
        st.divider()


def _history(s, o) -> None:
    rows = [{"When": f"{r['when']:%Y-%m-%d %H:%M}" if r["when"] else "-", "Type": r["type"], "Status": r["status"],
             "Subject": r["subject"], "Detail": r["detail"]} for r in repo.outreach_history(s, o.id)]
    df_table(rows, "No history.")


def _draft_editor(s, msg, cfg, kind_key: str) -> None:
    if msg.error:
        st.error(msg.error)
    subj = st.text_input("Subject", msg.subject, key=f"{kind_key}s{msg.id}")
    body = st.text_area("Body", msg.body, height=200, key=f"{kind_key}b{msg.id}")
    c = st.columns(5)
    if c[0].button("Save edits", key=f"{kind_key}save{msg.id}"):
        msg.subject, msg.body, msg.approved = subj, body, False  # editing withdraws approval
        st.success("Saved. Approval must be given again after editing.")
    if c[1].button("Approve", key=f"{kind_key}ap{msg.id}", disabled=msg.approved):
        repo.approve_message(s, msg.id, subj, body)
        st.rerun()
    if c[2].button("Send TEST follow-up", key=f"{kind_key}tst{msg.id}", disabled=not msg.approved,
                   help="Sends only to the configured test address."):
        test_cfg = dataclasses.replace(cfg, email_test_mode=True)
        try:
            res = send_followup(s, gmail_client(), msg.id, test_cfg)
            (st.success if res.ok else st.error)(res.message)
        except (PermissionError, GmailError) as exc:
            st.error(str(exc))
    if c[3].button("Send approved (live rules apply)", key=f"{kind_key}go{msg.id}", type="primary", disabled=not msg.approved):
        try:
            res = send_followup(s, gmail_client(), msg.id, cfg)
            (st.success if res.ok else st.error)(res.message)
        except (PermissionError, GmailError) as exc:
            st.error(str(exc))
    if c[4].button("Discard", key=f"{kind_key}disc{msg.id}"):
        repo.discard_message(s, msg.id)
        st.rerun()
    if not cfg.email_test_mode:
        st.warning("LIVE MODE: 'Send approved' will email the real recruiter. Safety checks are enforced by the sender.")


def render() -> None:
    page_header("Follow-ups", "Unanswered outreach only: sent, no reply, not unsubscribed, not closed, waiting period passed")
    cfg = settings()
    top = st.columns([3, 1])
    top[0].caption(f"Waiting period: {cfg.followup_wait_days} days; maximum follow-ups: {cfg.followup_max_count} (Settings). Every follow-up needs explicit approval and stays in the original Gmail thread.")
    if top[1].button("🔄 Refresh eligibility", use_container_width=True, key="fu_refresh"):
        st.rerun()

    now = datetime.now(UTC).replace(tzinfo=None)
    with db() as s:
        due = find_due_followups(s, now, cfg.followup_wait_days)
        due_ids = {o.id for o, _ in due}
        sent_pool = list(s.scalars(select(m.OutreachRecord).where(m.OutreachRecord.status.in_(["sent", "delivered"]))))
        upcoming = []
        for o in sent_pool:
            if o.id in due_ids or not o.sent_at:
                continue
            ok, reason = is_followup_eligible(o, now, cfg.followup_wait_days, cfg.followup_max_count)
            if not ok and reason.startswith("waiting period"):
                due_at = next_followup_due_date(o, cfg.followup_wait_days)
                if due_at is not None:
                    upcoming.append((o, due_at))
        fmsgs = list(s.scalars(select(m.EmailMessage).where(m.EmailMessage.kind == "followup")))
        drafts = [x for x in fmsgs if x.status == "draft" and not x.approved]
        approved = [x for x in fmsgs if x.status == "draft" and x.approved]
        sent = [x for x in fmsgs if x.status == "sent"]
        failed = [x for x in fmsgs if x.status == "failed"]
        skipped = list(s.scalars(select(m.FollowUp).where(m.FollowUp.status == "skipped")))

        tabs = st.tabs([f"Due now ({len(due)})", f"Upcoming ({len(upcoming)})", f"Drafts ({len(drafts)})",
                        f"Approved ({len(approved)})", f"Sent ({len(sent)})", f"Skipped ({len(skipped)})", f"Failed ({len(failed)})"])
        with tabs[0]:
            if not due:
                st.info("Nothing is due. Records appear here once the waiting period has passed with no reply.")
            for o, due_at in due:
                with st.expander(f"{_label(o)} | due {due_at:%Y-%m-%d}"):
                    c = st.columns(4)
                    if c[0].button("Generate follow-up", key=f"gen{o.id}", type="primary"):
                        try:
                            draft_followup(s, o.id, ai_manager=ai_manager())
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            st.error(friendly_error(exc))
                    if c[1].toggle("Preview thread", key=f"pv{o.id}"):
                        _thread_preview(o)
                    reason = st.text_input("Skip reason", key=f"sr{o.id}", placeholder="Required to skip")
                    if c[2].button("Skip", key=f"skip{o.id}"):
                        try:
                            repo.skip_followup(s, o.id, reason)
                            st.rerun()
                        except ValueError as exc:
                            st.error(str(exc))
                    if c[3].toggle("History", key=f"hi{o.id}"):
                        _history(s, o)
        with tabs[1]:
            df_table([{"Candidate": o.candidate.full_name, "Recruiter": o.recruiter.email, "Job": o.job.title if o.job else "",
                       "Sent": f"{o.sent_at:%Y-%m-%d}", "Eligible on": f"{d:%Y-%m-%d}"} for o, d in sorted(upcoming, key=lambda t: t[1])],
                     "No upcoming follow-ups.")
        for idx, group, kind in ((2, drafts, "d"), (3, approved, "a")):
            with tabs[idx]:
                if not group:
                    st.info("None.")
                for msg in group:
                    with st.expander(f"{_label(msg.outreach)} | {'approved' if msg.approved else 'needs approval'}"):
                        if st.toggle("Preview thread", key=f"{kind}pv{msg.id}"):
                            _thread_preview(msg.outreach)
                        _draft_editor(s, msg, cfg, kind)
                        if st.toggle("History", key=f"{kind}hi{msg.id}"):
                            _history(s, msg.outreach)
        with tabs[4]:
            df_table([{"Candidate": x.outreach.candidate.full_name, "To": x.to_address, "Subject": x.subject,
                       "Sent": f"{x.sent_at:%Y-%m-%d %H:%M}" if x.sent_at else "", "Mode": "test" if x.test_mode else "live",
                       "Message ID": x.rfc_message_id or x.gmail_message_id} for x in sent], "No follow-ups sent yet.")
        with tabs[5]:
            rows = []
            for f in skipped:
                ev = s.scalars(select(m.ActivityLog).where(m.ActivityLog.entity_id == f.outreach_id,
                                                           m.ActivityLog.action == "followup.skip").order_by(m.ActivityLog.created_at.desc())).first()
                rows.append({"Candidate": f.outreach.candidate.full_name, "Recruiter": f.outreach.recruiter.email,
                             "Reason": (ev.details or {}).get("reason", "") if ev else "", "When": f"{f.updated_at:%Y-%m-%d}"})
            df_table(rows, "Nothing skipped.")
        with tabs[6]:
            if not failed:
                st.info("No failed follow-ups.")
            for msg in failed:
                with st.expander(f"{_label(msg.outreach)}"):
                    _draft_editor(s, msg, cfg, "f")


def render_replies() -> None:
    page_header("Reply Management", "Read-only inbox synchronisation matched to your outreach")
    cfg = settings()
    gm = gmail_client().status()
    top = st.columns([1, 1, 1, 1, 1])
    days = top[4].number_input("Look back (days)", 1, 120, 30)
    if top[0].button("🔗 Connect Gmail", key="rp_conn", disabled=gm["connected"],
                     help="Starts the Google OAuth consent flow in a browser window on this computer."):
        try:
            email = gmail_client().connect()
            st.success(f"Connected as {email}")
        except GmailError as exc:
            st.error(str(exc))
    if top[3].button("🔄 Refresh", key="rp_refresh"):
        st.rerun()
    st.caption(f"Gmail: {'connected as ' + gm['email'] if gm['connected'] else gm['message']}")
    with db() as s:
        if top[1].button("Sync via Gmail API", type="primary", disabled=not gm["connected"]):
            try:
                r = sync_gmail(s, gmail_client(), int(days))
                st.success(f"Checked {r.checked}: {r.replies} new reply(ies), {r.bounces} bounce(s), {r.unsubscribes} unsubscribe(s), {r.delivered} delivery confirmation(s).")
                for e in r.errors:
                    st.warning(e)
            except GmailError as exc:
                st.error(str(exc))
        if top[2].button("Sync via IMAP (read-only)", disabled=not (cfg.imap_user and cfg.imap_password),
                         help=None if cfg.imap_user else "Set IMAP_USER / IMAP_PASSWORD in .env"):
            try:
                r = sync_imap(s, cfg, int(days))
                st.success(f"Checked {r.checked}: {r.replies} new reply(ies), {r.bounces} bounce(s).")
            except Exception as exc:  # noqa: BLE001
                st.error(friendly_error(exc) if isinstance(exc, ValueError) else "IMAP sync failed. Check host/credentials.")

        st.caption("Statuses: pending, sent, delivered (only when verifiable), replied, follow_up_due (derived), failed, unsubscribed, closed.")
        flt = st.selectbox("Status filter", ["all", "sent", "replied", "failed", "unsubscribed", "closed"], key="rp_flt")
        q = select(m.OutreachRecord).order_by(m.OutreachRecord.updated_at.desc())
        if flt != "all":
            q = q.where(m.OutreachRecord.status == flt)
        records = list(s.scalars(q.limit(200)))
        if not records:
            st.info("No outreach records for this filter.")
        for o in records:
            with st.expander(f"{o.status.upper()} · {_label(o)}"):
                c = st.columns(4)
                if o.gmail_thread_id:
                    c[0].link_button("Open Gmail thread", GMAIL_THREAD_URL.format(o.gmail_thread_id))
                else:
                    c[0].caption("No Gmail thread id yet")
                if c[1].button("Mark replied", key=f"mr{o.id}", disabled=o.status in ("replied", "closed", "unsubscribed")):
                    repo.manual_mark_replied(s, o.id, "Marked manually from Reply Management")
                    st.rerun()
                if c[2].button("Mark closed", key=f"mc{o.id}", disabled=o.status == "closed"):
                    repo.close_outreach(s, o.id)
                    st.rerun()
                if c[3].button("Mark unsubscribed", key=f"mu{o.id}", disabled=o.recruiter.unsubscribed):
                    repo.mark_unsubscribed(s, o.recruiter_id)
                    st.rerun()
                for msg in sorted([x for x in o.messages if x.direction == "inbound"], key=lambda x: x.sent_at or x.created_at):
                    st.markdown(f"**From:** {msg.from_address}  \n**Subject:** {msg.subject}  \n**Date:** {(msg.sent_at or msg.created_at):%Y-%m-%d %H:%M}")
                    st.text((msg.body or "(no preview available)")[:800])
                if st.toggle("History", key=f"rh{o.id}"):
                    _history(s, o)
        last = s.scalars(select(m.ActivityLog).where(m.ActivityLog.action == "reply.detected").order_by(m.ActivityLog.created_at.desc())).first()
        st.caption(f"Last detected reply event: {last.created_at:%Y-%m-%d %H:%M} UTC" if last else "No replies detected yet.")
