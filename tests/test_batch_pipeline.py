from backend import models as m
from backend import repositories as repo
from backend.database import Base, make_session_factory
from backend.schemas import CandidateIn, JobIn
from services.batch_pipeline import prepare_batch_drafts


def test_batch_pipeline_previews_then_creates_only_unapproved_drafts():
    factory = make_session_factory("sqlite:///:memory:")
    engine = factory.kw["bind"]
    Base.metadata.create_all(engine)
    session = factory()
    try:
        candidate = repo.create_candidate(session, CandidateIn(
            full_name="Jane Doe", email="jane@example.com", primary_role="Python Developer",
            skills=["Python", "AWS"], years_experience=6,
        ))
        job, _ = repo.add_job(session, JobIn(
            title="Python Developer", company="Acme", recruiter_name="Sam Lee",
            recruiter_email="sam@acme.com", required_skills=["Python", "AWS"],
        ))
        job.status = "approved"

        preview = prepare_batch_drafts(session, min_match_score=0, dry_run=True)
        assert preview.considered == 1 and preview.created == 0
        assert session.query(m.EmailMessage).count() == 0

        result = prepare_batch_drafts(session, min_match_score=0, dry_run=False)
        assert result.created == 1 and result.skipped == 0
        message = session.query(m.EmailMessage).one()
        assert message.status == "draft" and message.approved is False
        assert "attached my resume" not in message.body.lower()
        assert session.query(m.OutreachRecord).one().status == "draft"
    finally:
        session.close()
        engine.dispose()
