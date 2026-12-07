"""Pure follow-up eligibility rules (no database imports so they are trivially testable)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


def _g(o: Any, k: str, d=None):
    return o.get(k, d) if isinstance(o, dict) else getattr(o, k, d)


def followup_due_date(sent_at: datetime, wait_days: int = 7) -> datetime:
    return sent_at + timedelta(days=wait_days)


def is_followup_eligible(outreach: Any, now: datetime, wait_days: int = 7) -> tuple[bool, str]:
    """All must hold: original sent (real send), no reply, no unsubscribe, no prior follow-up, wait period elapsed."""
    if _g(outreach, "status") not in ("sent", "delivered"):
        return False, f"status is '{_g(outreach, 'status')}', not 'sent'"
    sent_at = _g(outreach, "sent_at")
    if not sent_at:
        return False, "original message was not successfully sent"
    if _g(outreach, "replied_at"):
        return False, "a reply was already received"
    rec = _g(outreach, "recruiter")
    if rec is not None and _g(rec, "unsubscribed", False):
        return False, "recruiter unsubscribed"
    for msg in _g(outreach, "messages", []) or []:
        if _g(msg, "direction", "outbound") == "inbound":
            return False, "an inbound message exists"
        if _g(msg, "kind") == "followup" and _g(msg, "status") == "sent":
            return False, "follow-up already sent"
    for f in _g(outreach, "followups", []) or []:
        if _g(f, "status") == "sent":
            return False, "follow-up already sent"
        if _g(f, "status") == "skipped":
            return False, "follow-up was skipped"
    due = followup_due_date(sent_at, wait_days)
    if now < due:
        return False, f"waiting period not elapsed (due {due:%Y-%m-%d})"
    return True, "eligible"


def display_status(outreach: Any, now: datetime, wait_days: int = 7) -> str:
    """Status shown to users. 'follow_up_due' is derived (never stored): sent/delivered + waiting period elapsed."""
    ok, _ = is_followup_eligible(outreach, now, wait_days)
    return "follow_up_due" if ok else (_g(outreach, "status") or "")
