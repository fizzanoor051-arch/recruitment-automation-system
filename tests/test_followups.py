from datetime import datetime, timedelta

from services.followup_rules import is_followup_eligible
from services.reply_matching import (
    classify_inbound,
    detect_unsubscribe,
    extract_address,
    match_inbound,
    normalize_subject,
)

NOW = datetime(2026, 12, 20, 12, 0)


def _o(**kw):
    base = {"status": "sent", "sent_at": NOW - timedelta(days=8), "replied_at": None, "recruiter": {"unsubscribed": False},
            "messages": [{"kind": "initial", "status": "sent", "direction": "outbound"}], "followups": []}
    base.update(kw)
    return base


def test_eligible_after_7_days():
    assert is_followup_eligible(_o(), NOW) == (True, "eligible")


def test_not_eligible_cases():
    assert not is_followup_eligible(_o(sent_at=NOW - timedelta(days=6, hours=23)), NOW)[0]       # waiting period
    assert is_followup_eligible(_o(sent_at=NOW - timedelta(days=7)), NOW)[0]                       # boundary: exactly 7 days
    assert "reply" in is_followup_eligible(_o(replied_at=NOW - timedelta(days=1)), NOW)[1]
    assert "unsubscribed" in is_followup_eligible(_o(recruiter={"unsubscribed": True}), NOW)[1]
    assert "already sent" in is_followup_eligible(_o(messages=[{"kind": "followup", "status": "sent"}]), NOW)[1]
    assert "already sent" in is_followup_eligible(_o(followups=[{"status": "sent"}]), NOW)[1]
    assert not is_followup_eligible(_o(status="draft"), NOW)[0]
    assert not is_followup_eligible(_o(status="failed"), NOW)[0]
    assert not is_followup_eligible(_o(sent_at=None), NOW)[0]
    assert not is_followup_eligible(_o(messages=[{"kind": "reply", "direction": "inbound", "status": "received"}]), NOW)[0]


def test_custom_wait_period():
    assert not is_followup_eligible(_o(sent_at=NOW - timedelta(days=8)), NOW, wait_days=10)[0]
    assert is_followup_eligible(_o(sent_at=NOW - timedelta(days=3)), NOW, wait_days=3)[0]


INDEX = [{"id": "o1", "thread_id": "T1", "rfc_ids": {"<abc@gmail.com>"}, "recruiter_email": "sam@acme.com", "subject": "Python Developer - Jane (Acme)"},
         {"id": "o2", "thread_id": "T2", "rfc_ids": {"<def@gmail.com>"}, "recruiter_email": "lee@globex.com", "subject": "Java Dev - Jane"}]


def test_match_by_thread_headers_and_subject():
    assert match_inbound({"thread_id": "T2", "headers": {}}, INDEX) == "o2"
    assert match_inbound({"thread_id": "X", "headers": {"In-Reply-To": "<abc@gmail.com>"}}, INDEX) == "o1"
    assert match_inbound({"thread_id": "X", "headers": {"References": "<zzz@x> <def@gmail.com>"}}, INDEX) == "o2"
    h = {"From": "Sam Lee <SAM@acme.com>", "Subject": "RE: Python Developer - Jane (Acme)"}
    assert match_inbound({"thread_id": "", "headers": h}, INDEX) == "o1"
    assert match_inbound({"thread_id": "", "headers": {"From": "other@x.com", "Subject": "Python Developer - Jane (Acme)"}}, INDEX) is None
    assert match_inbound({"thread_id": "", "headers": {"From": "sam@acme.com", "Subject": "Totally different"}}, INDEX) is None


def test_classification():
    own = {"me@gmail.com"}
    assert classify_inbound({"From": "Me <me@gmail.com>"}, own) == "own"
    assert classify_inbound({"From": "Mail Delivery Subsystem <mailer-daemon@googlemail.com>", "Subject": "Delivery Status Notification (Failure)"}, own) == "bounce"
    assert classify_inbound({"From": "sam@acme.com", "Subject": "Automatic reply: Python"}, own) == "auto_reply"
    assert classify_inbound({"From": "sam@acme.com", "Subject": "Re: Python", "Auto-Submitted": "auto-replied"}, own) == "auto_reply"
    assert classify_inbound({"From": "sam@acme.com", "Subject": "Re: Python"}, own) == "reply"


def test_unsubscribe_and_helpers():
    assert detect_unsubscribe("Please remove me from your list") and detect_unsubscribe("UNSUBSCRIBE")
    assert not detect_unsubscribe("Happy to chat tomorrow")
    assert extract_address("Sam <Sam@Acme.com>") == "sam@acme.com"
    assert normalize_subject("Re: RE: Fwd: Hello  World") == "hello world"


def test_delivered_status_is_eligible_and_display_status_derives_follow_up_due():
    from services.followup_rules import display_status
    assert is_followup_eligible(_o(status="delivered"), NOW)[0]
    assert display_status(_o(), NOW) == "follow_up_due"
    assert display_status(_o(sent_at=NOW - timedelta(days=2)), NOW) == "sent"
    assert display_status(_o(status="replied", replied_at=NOW), NOW) == "replied"


def test_configured_multiple_followups_wait_from_latest_real_followup():
    from services.followup_rules import next_followup_due_date

    first_sent = NOW - timedelta(days=8)
    second_sent = NOW - timedelta(days=2)
    outreach = _o(messages=[
        {"kind": "initial", "status": "sent", "direction": "outbound"},
        {"kind": "followup", "status": "sent", "direction": "outbound", "sent_at": first_sent},
        {"kind": "followup", "status": "sent", "direction": "outbound", "sent_at": second_sent},
    ])
    assert not is_followup_eligible(outreach, NOW, wait_days=7, max_count=3)[0]
    assert next_followup_due_date(outreach, 7) == second_sent + timedelta(days=7)
    assert not is_followup_eligible(outreach, NOW, wait_days=7, max_count=2)[0]


def test_test_mode_followup_does_not_consume_real_followup_limit():
    outreach = _o(messages=[
        {"kind": "initial", "status": "sent", "direction": "outbound"},
        {"kind": "followup", "status": "sent", "direction": "outbound", "test_mode": True},
    ])
    assert is_followup_eligible(outreach, NOW, max_count=1) == (True, "eligible")
