"""Pure follow-up eligibility rules (no database imports so they are trivially testable)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


def _g(o: Any, k: str, d=None):
    return o.get(k, d) if isinstance(o, dict) else getattr(o, k, d)


def _sent_followups(outreach: Any) -> list[Any]:
    """Return sent follow-up messages, de-duplicating matching FollowUp rows."""
    messages = [
        msg for msg in (_g(outreach, "messages", []) or [])
        if _g(msg, "kind") == "followup" and _g(msg, "status") == "sent"
        and _g(msg, "direction", "outbound") == "outbound"
        and not _g(msg, "test_mode", False)
    ]
    if messages:
        return messages
    # Compatibility with older records where only the FollowUp row was updated.
    return [f for f in (_g(outreach, "followups", []) or []) if _g(f, "status") == "sent"]


def _last_followup_sent_at(outreach: Any, sent: list[Any]):
    values = [_g(item, "sent_at") or _g(item, "updated_at") for item in sent]
    values = [value for value in values if value is not None]
    return max(values) if values else _g(outreach, "sent_at")


def followup_due_date(sent_at: datetime, wait_days: int = 7) -> datetime:
    return sent_at + timedelta(days=wait_days)


def next_followup_due_date(outreach: Any, wait_days: int = 7) -> datetime | None:
    """Calculate the next due date from the latest real follow-up, or initial send."""
    sent_at = _g(outreach, "sent_at")
    if not sent_at:
        return None
    sent = _sent_followups(outreach)
    return followup_due_date(_last_followup_sent_at(outreach, sent), wait_days)


def is_followup_eligible(
    outreach: Any, now: datetime, wait_days: int = 7, max_count: int = 1,
) -> tuple[bool, str]:
    """Require real initial send, no reply/unsubscribe, wait period and remaining follow-up allowance."""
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
    for followup in _g(outreach, "followups", []) or []:
        if _g(followup, "status") == "skipped":
            return False, "follow-up was skipped"

    sent = _sent_followups(outreach)
    limit = max(0, int(max_count))
    if len(sent) >= limit:
        return False, "maximum follow-up count reached" if limit > 1 else "follow-up already sent"

    due = next_followup_due_date(outreach, wait_days)
    if now < due:
        return False, f"waiting period not elapsed (due {due:%Y-%m-%d})"
    return True, "eligible"


def display_status(outreach: Any, now: datetime, wait_days: int = 7, max_count: int = 1) -> str:
    """Status shown to users. 'follow_up_due' is derived (never stored)."""
    ok, _ = is_followup_eligible(outreach, now, wait_days, max_count)
    return "follow_up_due" if ok else (_g(outreach, "status") or "")
