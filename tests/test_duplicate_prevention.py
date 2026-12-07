"""Duplicate prevention at the DB-constraint level (in-memory SQLite)."""
import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy.exc import IntegrityError

from backend import models as m
from backend.database import Base, make_session_factory


def test_unique_constraints_enforced_by_database():
    factory = make_session_factory("sqlite:///:memory:")
    Base.metadata.create_all(factory.kw["bind"])
    s = factory()
    s.add(m.Recruiter(email="A@x.com", email_normalized="a@x.com"))
    s.commit()
    s.add(m.Recruiter(email="a@X.com", email_normalized="a@x.com"))
    with pytest.raises(IntegrityError):
        s.commit()
    s.rollback()
    c = m.Candidate(full_name="J", email="j@x.com", email_normalized="j@x.com")
    r = s.query(m.Recruiter).first()
    s.add(c)
    s.commit()
    s.add(m.OutreachRecord(dedupe_key="k1", candidate_id=c.id, recruiter_id=r.id))
    s.commit()
    s.add(m.OutreachRecord(dedupe_key="k1", candidate_id=c.id, recruiter_id=r.id))
    with pytest.raises(IntegrityError):
        s.commit()
