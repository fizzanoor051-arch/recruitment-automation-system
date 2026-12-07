from datetime import datetime, timedelta

from services.followup_rules import is_followup_eligible

NOW = datetime(2026, 12, 7, 12, 0)


def _o(**kw):
    base = {"status": "sent", "sent_at": NOW - timedelta(days=8), "replied_at": None, "recruiter": {"unsubscribed": False},
            "messages": [{"kind": "initial", "status": "sent", "direction": "outbound"}], "followups": []}
    base.update(kw)
    return base


def test_skipped_followup_is_not_eligible_again():
    ok, reason = is_followup_eligible(_o(followups=[{"status": "skipped"}]), NOW)
    assert not ok and "skipped" in reason


def test_pending_or_drafted_followup_record_does_not_block_eligibility():
    assert is_followup_eligible(_o(followups=[{"status": "drafted"}]), NOW)[0]
