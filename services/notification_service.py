"""In-app notifications (no external messaging). Derived from current database state."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import models as m
from services.followup_sender import find_due_followups


def collect_notifications(session: Session, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(UTC).replace(tzinfo=None)
    items: list[dict] = []
    due = find_due_followups(session, now)
    if due:
        items.append({"level": "warning", "title": f"{len(due)} follow-up(s) due", "page": "Follow-ups"})
    cutoff = now - timedelta(days=2)
    new_replies = list(session.scalars(select(m.OutreachRecord).where(m.OutreachRecord.replied_at >= cutoff)))
    if new_replies:
        items.append({"level": "success", "title": f"{len(new_replies)} new reply(ies) in the last 2 days", "page": "Reply Management"})
    failed = session.scalar(select(m.EmailMessage.id).where(m.EmailMessage.status == "failed"))
    if failed:
        items.append({"level": "error", "title": "Some emails failed to send", "page": "Email Outreach"})
    unapproved = session.scalar(select(m.EmailMessage.id).where(m.EmailMessage.status == "draft", m.EmailMessage.approved.is_(False)))
    if unapproved:
        items.append({"level": "info", "title": "Drafts are waiting for your review", "page": "Email Outreach"})
    return items
