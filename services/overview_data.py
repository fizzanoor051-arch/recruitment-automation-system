"""Database-backed numbers for the Overview page. Pure helpers are separated from DB loading so they can be unit tested."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

FUNNEL_STAGES = ["Discovered", "Filtered", "Qualified", "Drafted", "Approved", "Sent", "Replied"]


def build_funnel(*, jobs_total: int, jobs_filtered: int, jobs_qualified: int, drafted: int, approved: int,
                 sent: int, replied: int) -> list[dict]:
    """Return the funnel as rows. Counts are taken as given (all come from DB queries); nothing is estimated."""
    values = [jobs_total, jobs_filtered, jobs_qualified, drafted, approved, sent, replied]
    rows = []
    for stage, v in zip(FUNNEL_STAGES, values):
        rows.append({"Stage": stage, "Count": int(v)})
    return rows


def attention_items(*, candidates_without_resume: int, recruiters_without_email: int, gmail_connected: bool,
                    ai_configured: bool, resumes_awaiting_approval: int, outreach_awaiting_approval: int,
                    followups_due: int, failed_emails: int, replies_recent: int) -> list[dict]:
    """Items for the 'Needs attention' panel. Each carries the page where the user can resolve it."""
    items: list[dict] = []

    def add(level: str, text: str, page: str) -> None:
        items.append({"level": level, "text": text, "page": page})

    if candidates_without_resume:
        add("warning", f"{candidates_without_resume} candidate(s) have no resume uploaded", "Candidates")
    if recruiters_without_email:
        add("warning", f"{recruiters_without_email} recruiter(s) have no email address", "Recruiters")
    if not gmail_connected:
        add("error", "Gmail is not connected", "Integrations")
    if not ai_configured:
        add("warning", "No AI provider is configured (manual and no-AI features still work)", "Integrations")
    if resumes_awaiting_approval:
        add("info", f"{resumes_awaiting_approval} customized resume(s) awaiting approval", "AI Customization")
    if outreach_awaiting_approval:
        add("info", f"{outreach_awaiting_approval} outreach draft(s) awaiting approval", "Email Outreach")
    if followups_due:
        add("warning", f"{followups_due} follow-up(s) due", "Follow-ups")
    if failed_emails:
        add("error", f"{failed_emails} email(s) failed to send", "Email Outreach")
    if replies_recent:
        add("success", f"{replies_recent} reply(ies) detected in the last 7 days", "Reply Management")
    return items


def rate(numerator: int, denominator: int) -> float:
    return round(100 * numerator / denominator, 1) if denominator else 0.0


def load_snapshot(session, *, wait_days: int, gmail_connected: bool, ai_configured: bool, now: datetime | None = None) -> dict[str, Any]:
    """Run the real queries. Every number on the Overview page comes from here."""
    from datetime import timedelta

    from sqlalchemy import func, select

    from backend import models as m
    from services.followup_sender import find_due_followups

    now = now or datetime.now(UTC).replace(tzinfo=None)

    def count(stmt) -> int:
        return int(session.scalar(stmt) or 0)

    C, J, R, O, E = m.Candidate, m.JobOpportunity, m.Recruiter, m.OutreachRecord, m.EmailMessage
    candidates = count(select(func.count()).select_from(C))
    resumed = count(select(func.count(func.distinct(m.Resume.candidate_id))))
    jobs_total = count(select(func.count()).select_from(J))
    jobs_qualified = count(select(func.count()).select_from(J).where(J.status.in_(["qualified", "approved"])))
    jobs_rejected = count(select(func.count()).select_from(J).where(J.status.in_(["rejected", "filtered_out"])))
    jobs_filtered = jobs_total - count(select(func.count()).select_from(J).where(J.status == "new"))
    recruiters = count(select(func.count()).select_from(R))
    pending_recruiters = count(select(func.count()).select_from(R).where(~R.id.in_(select(O.recruiter_id))))
    no_email = count(select(func.count()).select_from(R).where(R.email_normalized == ""))
    unsub = count(select(func.count()).select_from(R).where(R.unsubscribed.is_(True)))

    drafts = count(select(func.count()).select_from(E).where(E.kind == "initial", E.status == "draft"))
    approved_msgs = count(select(func.count()).select_from(E).where(E.kind == "initial", E.approved.is_(True)))
    awaiting = count(select(func.count()).select_from(E).where(E.status == "draft", E.approved.is_(False)))
    real_sent = count(select(func.count(func.distinct(E.outreach_id))).where(
        E.kind == "initial", E.status == "sent", E.test_mode.is_(False)))
    all_sent_initial = count(select(func.count()).select_from(E).where(E.kind == "initial", E.status == "sent"))
    fu_sent = count(select(func.count()).select_from(E).where(E.kind == "followup", E.status == "sent"))
    failed = count(select(func.count()).select_from(E).where(E.direction == "outbound", E.status == "failed"))
    replied = count(select(func.count()).select_from(O).where(O.replied_at.is_not(None)))
    replied_real = count(select(func.count(func.distinct(O.id))).select_from(O).join(E, E.outreach_id == O.id).where(
        O.replied_at.is_not(None), E.kind == "initial", E.status == "sent", E.test_mode.is_(False)))
    recent_replies = count(select(func.count()).select_from(O).where(O.replied_at >= now - timedelta(days=7)))
    cust_pending = count(select(func.count()).select_from(m.ResumeCustomization).where(m.ResumeCustomization.approved.is_(False)))
    due = len(find_due_followups(session, now, wait_days))
    contacted_jobs = count(select(func.count(func.distinct(O.job_id))).select_from(O).join(E, E.outreach_id == O.id).where(
        E.kind == "initial", E.status == "sent", E.test_mode.is_(False), O.job_id.is_not(None)))
    replied_jobs = count(select(func.count(func.distinct(O.job_id))).where(O.replied_at.is_not(None), O.job_id.is_not(None)))

    return {
        "candidates": candidates, "candidates_without_resume": max(candidates - resumed, 0),
        "jobs": jobs_total, "qualified": jobs_qualified, "jobs_rejected": jobs_rejected,
        "recruiters": recruiters, "pending_recruiters": pending_recruiters, "recruiters_without_email": no_email,
        "unsubscribed": unsub, "drafts": drafts, "approved_drafts": approved_msgs, "awaiting_approval": awaiting,
        "sent": real_sent, "sent_incl_test": all_sent_initial, "followups_sent": fu_sent, "failed": failed,
        "replied": replied, "replied_real": replied_real, "recent_replies": recent_replies,
        "followups_due": due, "resumes_awaiting_approval": cust_pending,
        "reply_rate": rate(replied_real, real_sent), "reply_rate_den": real_sent,
        "conversion_rate": rate(replied_jobs, contacted_jobs), "conversion_den": contacted_jobs,
        "funnel": build_funnel(jobs_total=jobs_total, jobs_filtered=jobs_filtered, jobs_qualified=jobs_qualified,
                               drafted=drafts + all_sent_initial, approved=approved_msgs, sent=all_sent_initial, replied=replied),
        "attention": attention_items(
            candidates_without_resume=max(candidates - resumed, 0), recruiters_without_email=no_email,
            gmail_connected=gmail_connected, ai_configured=ai_configured, resumes_awaiting_approval=cust_pending,
            outreach_awaiting_approval=awaiting, followups_due=due, failed_emails=failed, replies_recent=recent_replies),
    }


def recent_events(session, limit: int = 15) -> list[dict]:
    """Recent real outreach events with candidate, recruiter, job and status (from email_messages)."""
    from sqlalchemy import select

    from backend import models as m
    rows = session.scalars(select(m.EmailMessage).order_by(m.EmailMessage.created_at.desc()).limit(limit))
    out = []
    for e in rows:
        o = e.outreach
        when = e.sent_at or e.created_at
        out.append({"Date": when.strftime("%Y-%m-%d %H:%M") if when else "-", "Event": f"{e.direction} {e.kind}",
                    "Candidate": o.candidate.full_name if o and o.candidate else "-",
                    "Recruiter": (o.recruiter.email if o and o.recruiter else "-"),
                    "Job": (o.job.title if o and o.job else "-"), "Status": e.status + (" (test)" if e.test_mode else "")})
    return out
