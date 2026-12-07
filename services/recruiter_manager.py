"""Recruiter/contact management. NEVER guesses or fabricates contact details."""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import models as m
from backend import repositories as repo
from backend.schemas import RecruiterIn, normalize_email, validate_email
from services.text_utils import extract_emails


def add_recruiter(s: Session, name: str, email: str, company: str = "", phone: str = "", notes: str = "") -> m.Recruiter:
    return repo.create_recruiter_strict(s, RecruiterIn(name=name, email=email, company=company, phone=phone, notes=notes))


def search_recruiters(s: Session, query: str = "") -> list[m.Recruiter]:
    q = select(m.Recruiter).order_by(m.Recruiter.name)
    rows = list(s.scalars(q))
    ql = query.lower().strip()
    if not ql:
        return rows
    return [r for r in rows if ql in f"{r.name} {r.email} {r.company}".lower()]


def delete_recruiter(s: Session, recruiter_id: str, confirm: bool = False) -> None:
    if not confirm:
        raise PermissionError("Deletion requires explicit confirmation")
    r = s.get(m.Recruiter, recruiter_id)
    if not r:
        raise repo.NotFoundError("Recruiter not found")
    repo.log_activity(s, "recruiter.delete", "recruiter", r.id)
    s.delete(r)


__all__ = ["extract_emails", "add_recruiter", "search_recruiters", "delete_recruiter", "validate_email", "normalize_email"]
