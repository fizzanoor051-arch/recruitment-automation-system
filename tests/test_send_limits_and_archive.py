"""NOTE: written but NOT executed in the authoring sandbox (SQLAlchemy was not installable there). Run with pytest."""
from datetime import datetime

from services.gmail_sender import daily_limit_reached


def test_daily_limit_logic():
    assert daily_limit_reached(25, 25) is True
    assert daily_limit_reached(24, 25) is False
    assert daily_limit_reached(0, 0) is True  # limit 0 blocks all live sending


def test_archive_and_primary_resume(tmp_path):
    from backend import repositories as repo
    from backend.database import Base, make_session_factory
    from backend.schemas import CandidateIn
    import backend.models  # noqa: F401
    factory = make_session_factory(f"sqlite:///{tmp_path/'t.db'}")
    Base.metadata.create_all(factory.kw["bind"])
    with factory() as s:
        c = repo.create_candidate(s, CandidateIn(full_name="Jane Doe", email="jane@example.com"))
        r1 = repo.add_resume(s, c.id, "a.docx", "a.docx", is_default=True)
        r2 = repo.add_resume(s, c.id, "b.docx", "b.docx")
        repo.set_primary_resume(s, c.id, r2.id)
        assert (r1.is_default, r2.is_default) == (False, True)
        repo.archive_candidate(s, c.id)
        assert repo.get_candidate(s, c.id).status == "archived"
        assert len(repo.get_candidate(s, c.id).resumes) == 2  # nothing deleted
        repo.unarchive_candidate(s, c.id)
        assert repo.get_candidate(s, c.id).status == "active"
