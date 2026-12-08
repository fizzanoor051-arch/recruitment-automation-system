"""Follow-up discovery, drafting (threaded) and sending (always user-approved)."""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import models as m
from backend import repositories as repo
from config.settings import Settings, get_settings
from services.email_generator import generate_followup_email
from services.followup_rules import followup_due_date, is_followup_eligible
from services.gmail_sender import SendResult, send_message


def find_due_followups(session: Session, now: datetime | None = None, wait_days: int | None = None,
                       candidate_id: str | None = None) -> list[tuple[m.OutreachRecord, datetime]]:
    now = now or datetime.now(UTC).replace(tzinfo=None)
    wait = wait_days if wait_days is not None else get_settings().followup_wait_days
    q = select(m.OutreachRecord).where(m.OutreachRecord.status.in_(["sent", "delivered"]))
    if candidate_id:
        q = q.where(m.OutreachRecord.candidate_id == candidate_id)
    out = []
    for o in session.scalars(q):
        ok, _ = is_followup_eligible(o, now, wait)
        if ok:
            out.append((o, followup_due_date(o.sent_at, wait)))
    return sorted(out, key=lambda t: t[1])


def draft_followup(session: Session, outreach_id: str) -> m.EmailMessage:
    o = session.get(m.OutreachRecord, outreach_id)
    if o is None:
        raise repo.NotFoundError("Outreach not found")
    ok, reason = is_followup_eligible(o, datetime.now(UTC).replace(tzinfo=None), get_settings().followup_wait_days)
    if not ok:
        raise PermissionError(f"Follow-up not allowed: {reason}")
    first = next((x for x in o.messages if x.kind == "initial"), None)
    d = generate_followup_email(o.candidate, o.recruiter, o.job or {"title": "", "company": ""}, first.subject if first else "")
    return repo.create_followup_draft(session, outreach_id, d.subject, d.body)


def send_followup(session: Session, gmail, message_id: str, settings: Settings | None = None) -> SendResult:
    """Requires message.approved (user approval) - enforced inside send_message."""
    return send_message(session, gmail, message_id, settings)
