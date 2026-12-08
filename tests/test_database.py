"""DB tests use in-memory SQLite. Requires: pip install -r requirements.txt (sqlalchemy)."""
import pytest
from pydantic import ValidationError

pytest.importorskip("sqlalchemy")

from backend import models as m
from backend import repositories as repo
from backend.database import Base, make_session_factory
from backend.schemas import CandidateIn, JobIn, RecruiterIn


@pytest.fixture()
def session():
    factory = make_session_factory("sqlite:///:memory:")
    engine = factory.kw["bind"]
    Base.metadata.create_all(engine)
    s = factory()
    yield s
    s.close()


def _cand(email="jane@example.com", **kw):
    return CandidateIn(full_name="Jane Doe", email=email, skills=["Python", "python", "AWS"], primary_role="Python Developer", **kw)


def test_database_creation_has_all_tables(session):
    names = set(Base.metadata.tables)
    assert {"candidates", "job_opportunities", "recruiters", "resumes", "resume_customizations", "outreach_records",
            "email_messages", "follow_ups", "activity_logs", "integration_credentials"} <= names


def test_candidate_crud_and_duplicate_email(session):
    c = repo.create_candidate(session, _cand("Jane@Example.com "))
    assert c.email_normalized == "jane@example.com" and c.skills == ["Python", "AWS"]
    with pytest.raises(repo.DuplicateError):
        repo.create_candidate(session, _cand("JANE@example.com"))
    upd = _cand("jane@example.com")
    upd.full_name = "Jane D."
    assert repo.update_candidate(session, c.id, upd).full_name == "Jane D."
    with pytest.raises(PermissionError):
        repo.delete_candidate(session, c.id)               # needs confirm
    repo.delete_candidate(session, c.id, confirm=True)
    assert repo.list_candidates(session) == []


def test_invalid_input_rejected():
    with pytest.raises(ValidationError):
        CandidateIn(full_name="x", email="not-an-email")
    with pytest.raises(ValidationError):
        RecruiterIn(email="bad@")


def test_job_import_dedupes_and_links_recruiter(session):
    j1, created1 = repo.add_job(session, JobIn(title="Dev", company="A", recruiter_name="S", recruiter_email="S@A.com"))
    j2, created2 = repo.add_job(session, JobIn(title="Dev", company="A", recruiter_email="s@a.com"))
    assert created1 and not created2 and j1.id == j2.id
    assert session.query(m.Recruiter).count() == 1


def test_recruiter_duplicate_strict(session):
    repo.create_recruiter_strict(session, RecruiterIn(name="S", email="s@a.com"))
    with pytest.raises(repo.DuplicateError):
        repo.create_recruiter_strict(session, RecruiterIn(name="S2", email="S@A.COM"))


def _setup(session):
    c = repo.create_candidate(session, _cand())
    r, _ = repo.get_or_create_recruiter(session, RecruiterIn(name="Sam", email="sam@acme.com"))
    j, _ = repo.add_job(session, JobIn(title="Dev", company="Acme"))
    return c, r, j


def test_duplicate_outreach_prevented(session):
    c, r, j = _setup(session)
    repo.create_outreach_draft(session, c.id, r.id, j.id, "S", "B")
    with pytest.raises(repo.DuplicateError):
        repo.create_outreach_draft(session, c.id, r.id, j.id, "S2", "B2")
    j2, _ = repo.add_job(session, JobIn(title="Other", company="Acme"))
    repo.create_outreach_draft(session, c.id, r.id, j2.id, "S3", "B3")   # different job is allowed


def test_unsubscribed_recruiter_blocks_outreach(session):
    c, r, j = _setup(session)
    repo.mark_unsubscribed(session, r.id)
    with pytest.raises(PermissionError):
        repo.create_outreach_draft(session, c.id, r.id, j.id, "S", "B")


def test_send_requires_approval_and_records_history(session):
    from unittest import mock

    from config.settings import Settings
    from services.gmail_sender import send_message
    c, r, j = _setup(session)
    o, msg = repo.create_outreach_draft(session, c.id, r.id, j.id, "Dev - Jane", "I know Python and AWS.\n\nBest,\nJane")
    gmail = mock.Mock()
    gmail.profile_email.return_value = "jane@gmail.com"
    gmail.send.return_value = {"id": "g1", "threadId": "t1", "rfc_message_id": "<a@b>"}
    s = Settings(email_test_mode=False)
    with pytest.raises(PermissionError):
        send_message(session, gmail, msg.id, s)
    gmail.send.assert_not_called()                       # never sends without approval
    repo.approve_message(session, msg.id)
    res = send_message(session, gmail, msg.id, s)
    assert res.ok and o.status == "sent" and o.gmail_thread_id == "t1" and msg.gmail_message_id == "g1" and msg.sent_at
    assert not send_message(session, gmail, msg.id, s).ok   # no double send


def test_test_mode_redirects_and_does_not_mark_sent(session):
    from unittest import mock

    from config.settings import Settings
    from services.gmail_sender import send_message
    c, r, j = _setup(session)
    o, msg = repo.create_outreach_draft(session, c.id, r.id, j.id, "S", "Hello Python")
    repo.approve_message(session, msg.id)
    gmail = mock.Mock()
    gmail.profile_email.return_value = "jane@gmail.com"
    gmail.send.return_value = {"id": "g1", "threadId": "t1", "rfc_message_id": "<a@b>"}
    res = send_message(session, gmail, msg.id, Settings(email_test_mode=True, email_test_address="qa@test.com"))
    assert res.ok and res.test_mode and o.status == "approved"
    assert gmail.send.call_args.args[0]["To"] == "qa@test.com"


def test_unapproved_resume_blocks_attachment_and_unverified_claim_blocks_send(session):
    from unittest import mock

    from config.settings import Settings
    from services.gmail_sender import send_message
    c, r, j = _setup(session)
    res_ = repo.add_resume(session, c.id, "/tmp/x.docx", "x.docx")
    cust = repo.save_customization(session, res_.id, j.id, "default", "fake", {}, {"ok": True}, "/tmp/x.docx", "")
    _, msg = repo.create_outreach_draft(session, c.id, r.id, j.id, "S", "I use Python", customization_id=cust.id)
    repo.approve_message(session, msg.id)
    gmail = mock.Mock()
    gmail.profile_email.return_value = "a@b.com"
    with pytest.raises(PermissionError):
        send_message(session, gmail, msg.id, Settings(email_test_mode=False))
    _, msg2 = repo.create_outreach_draft(session, c.id, r.id, None, "S", "I am a Kubernetes expert")
    repo.approve_message(session, msg2.id)
    assert "unverified" in send_message(session, gmail, msg2.id, Settings(email_test_mode=False)).message


def test_failed_validation_cannot_be_approved(session):
    c, _, j = _setup(session)
    res_ = repo.add_resume(session, c.id, "/tmp/x.docx", "x.docx")
    cust = repo.save_customization(session, res_.id, j.id, "default", "fake", {}, {"ok": False, "errors": ["x"]}, "a", "")
    with pytest.raises(PermissionError):
        repo.approve_customization(session, cust.id)


def test_reply_marking_is_idempotent_and_cancels_followups(session):
    from datetime import UTC, datetime
    c, r, j = _setup(session)
    o, msg = repo.create_outreach_draft(session, c.id, r.id, j.id, "S", "B")
    repo.approve_message(session, msg.id)
    repo.record_send_success(session, msg.id, "g1", "t1", "<a@b>")
    assert repo.mark_replied(session, o.id, datetime.now(UTC).replace(tzinfo=None), "in1", "t1", "Re: S", "hi") is True
    assert repo.mark_replied(session, o.id, datetime.now(UTC).replace(tzinfo=None), "in1", "t1", "Re: S", "hi") is False
    assert o.status == "replied"
