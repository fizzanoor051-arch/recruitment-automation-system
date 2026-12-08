"""Reply synchronisation + credential store against in-memory SQLite (needs sqlalchemy)."""
from datetime import UTC, datetime, timedelta
from unittest import mock

import pytest

pytest.importorskip("sqlalchemy")

from backend import models as m
from backend import repositories as repo
from backend.database import Base, make_session_factory
from backend.schemas import CandidateIn, JobIn, RecruiterIn
from services.imap_reply_detector import sync_gmail


@pytest.fixture()
def session():
    factory = make_session_factory("sqlite:///:memory:")
    Base.metadata.create_all(factory.kw["bind"])
    s = factory()
    yield s
    s.close()


def _sent_outreach(session, email="sam@acme.com", job_title="Dev", thread="T1", rfc="<orig@gmail.com>"):
    cand = session.query(m.Candidate).first() or repo.create_candidate(session, CandidateIn(full_name="Jane", email="jane@x.com", skills=["Python"]))
    rec, _ = repo.get_or_create_recruiter(session, RecruiterIn(name="Sam", email=email))
    job, _ = repo.add_job(session, JobIn(title=job_title, company="Acme"))
    o, msg = repo.create_outreach_draft(session, cand.id, rec.id, job.id, "Dev - Jane", "Hi Python")
    repo.approve_message(session, msg.id)
    repo.record_send_success(session, msg.id, "g-" + thread, thread, rfc, from_address="jane@gmail.com")
    return o, rec


def _gmail(messages, thread_ids=("m_reply",)):
    g = mock.Mock()
    g.profile_email.return_value = "jane@gmail.com"
    g.get_thread_message_ids.return_value = list(thread_ids)
    g.list_messages.return_value = []
    g.get_message_meta.side_effect = lambda mid: messages[mid]
    return g


def _meta(mid, frm, subj, thread="T1", extra=None, snippet="ok thanks"):
    h = {"from": frm, "subject": subj}
    h.update(extra or {})
    return {"id": mid, "threadId": thread, "headers": h, "snippet": snippet, "internalDate": datetime.now(UTC).replace(tzinfo=None), "labels": []}


def test_reply_detected_idempotent_and_followup_blocked(session):
    from services.followup_rules import is_followup_eligible
    o, _ = _sent_outreach(session)
    g = _gmail({"m_reply": _meta("m_reply", "Sam <sam@acme.com>", "Re: Dev - Jane")})
    r1 = sync_gmail(session, g)
    assert r1.replies == 1 and o.status == "replied" and o.replied_at
    assert sync_gmail(session, g).replies == 0                         # idempotent
    o.sent_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=30)
    assert not is_followup_eligible(o, datetime.now(UTC).replace(tzinfo=None))[0]


def test_own_message_ignored_bounce_failed_autoreply_delivered(session):
    o, _ = _sent_outreach(session)
    g = _gmail({"own": _meta("own", "Jane <jane@gmail.com>", "Dev - Jane"),
                "bounce": _meta("bounce", "Mail Delivery Subsystem <mailer-daemon@googlemail.com>", "Delivery Status Notification (Failure)")},
               thread_ids=("own", "bounce"))
    r = sync_gmail(session, g)
    assert r.bounces == 1 and o.status == "failed" and r.replies == 0
    o2, _ = _sent_outreach(session, "lee@globex.com", "Other", thread="T2", rfc="<orig2@gmail.com>")
    g2 = _gmail({"auto": _meta("auto", "lee@globex.com", "Automatic reply: Other", thread="T2", extra={"auto-submitted": "auto-replied"})},
                thread_ids=("auto",))
    r2 = sync_gmail(session, g2)
    assert r2.replies == 0 and r2.delivered == 1 and o2.status == "delivered"


def test_unsubscribe_reply_blocks_recruiter(session):
    o, rec = _sent_outreach(session)
    g = _gmail({"m_reply": _meta("m_reply", "sam@acme.com", "Re: Dev - Jane", snippet="Please remove me from your list")})
    r = sync_gmail(session, g)
    assert r.unsubscribes == 1 and rec.unsubscribed and o.status == "unsubscribed"


def test_test_mode_sends_are_not_indexed_for_replies(session):
    cand = repo.create_candidate(session, CandidateIn(full_name="Jane", email="jane@x.com"))
    rec, _ = repo.get_or_create_recruiter(session, RecruiterIn(name="S", email="s@a.com"))
    o, msg = repo.create_outreach_draft(session, cand.id, rec.id, None, "S", "B")
    repo.approve_message(session, msg.id)
    repo.record_send_success(session, msg.id, "g", "T9", "<t@x>", test_mode=True)
    assert o.status == "approved" and sync_gmail(session, _gmail({})).checked == 0


def test_credential_service_encrypts(session):
    pytest.importorskip("cryptography")
    from types import SimpleNamespace

    from cryptography.fernet import Fernet

    from services import credential_service as cs
    from services import secure_store
    with mock.patch.object(secure_store, "get_settings", return_value=SimpleNamespace(secret_key=Fernet.generate_key().decode())):
        cs.save_api_key(session, "gemini", "AIza" + "x" * 30)
        row = session.query(m.IntegrationCredential).one()
        assert "AIza" not in row.encrypted_value
        assert cs.load_api_keys(session) == {"gemini": "AIza" + "x" * 30}
        assert "xxx" not in cs.stored_hints(session)["gemini"]
        cs.delete_api_key(session, "gemini")
        assert cs.load_api_keys(session) == {}
        with pytest.raises(ValueError):
            cs.save_api_key(session, "unknown", "k")
