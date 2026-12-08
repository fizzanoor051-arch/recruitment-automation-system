"""Recruiter extraction, validation, deduplication and source provenance.

Only extracts contact details explicitly present in supplied/authorized text.
It never guesses an email address or enriches contacts from private sources.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import models as m
from backend import repositories as repo
from backend.schemas import RecruiterIn, normalize_email, validate_email
from services.text_utils import extract_emails

_NAME_PATTERNS = (
    re.compile(r"(?im)^\s*(?:recruiter|contact|reach out to|please contact)\s*[:\-]\s*([A-Z][A-Za-z.'\-]+(?:\s+[A-Z][A-Za-z.'\-]+){0,3})\s*$"),
    re.compile(r"(?im)^\s*([A-Z][A-Za-z.'\-]+(?:\s+[A-Z][A-Za-z.'\-]+){1,3})\s*\|\s*(?:technical )?recruiter\b"),
    re.compile(r"(?im)^\s*([A-Z][A-Za-z.'\-]+(?:\s+[A-Z][A-Za-z.'\-]+){1,3})\s*[,—-]\s*(?:senior )?(?:technical )?recruiter\b"),
)
_COMPANY_PATTERNS = (
    re.compile(r"(?im)^\s*(?:company|client|organization)\s*[:\-]\s*(.{2,100})\s*$"),
    re.compile(r"(?im)^\s*(?:at|with)\s+([A-Z][A-Za-z0-9&.,' -]{1,70})(?:\s*[|,].*)?$"),
)
_URL_RE = re.compile(r"https?://[^\s)>]+", re.IGNORECASE)


@dataclass
class RecruiterExtraction:
    name: str = ""
    emails: list[str] = field(default_factory=list)
    company: str = ""
    source_url: str = ""
    source_label: str = ""
    confidence: dict[str, str] = field(default_factory=dict)
    raw_text_excerpt: str = ""


def _first_match(patterns: tuple[re.Pattern, ...], text: str) -> str:
    for pattern in patterns:
        match = pattern.search(text or "")
        if match:
            return " ".join(match.group(1).strip().split()).strip(" .,-|")
    return ""


def extract_recruiter_details(text: str, source_url: str = "", source_label: str = "") -> RecruiterExtraction:
    """Extract only literal evidence from the supplied post/signature."""
    raw = (text or "").strip()
    name = _first_match(_NAME_PATTERNS, raw)
    company = _first_match(_COMPANY_PATTERNS, raw)
    emails = []
    for address in extract_emails(raw):
        try:
            clean = validate_email(address)
        except ValueError:
            continue
        if clean not in emails:
            emails.append(clean)
    if not source_url:
        source_url = next(iter(_URL_RE.findall(raw)), "")
    return RecruiterExtraction(
        name=name, emails=emails, company=company, source_url=source_url.strip(),
        source_label=source_label.strip(),
        confidence={
            "name": "explicit_text_match" if name else "not_found",
            "company": "explicit_text_match" if company else "not_found",
            "email": "literal_email_in_source" if emails else "not_found",
        },
        raw_text_excerpt=raw[:1200],
    )


def _source_note(source: RecruiterExtraction) -> str:
    marker = "RECRUITER_SOURCE:"
    payload = {
        "source_url": source.source_url,
        "source_label": source.source_label,
        "confidence": source.confidence,
        "excerpt": source.raw_text_excerpt,
    }
    return marker + json.dumps(payload, ensure_ascii=False)


def get_source_metadata(recruiter: m.Recruiter) -> dict[str, Any]:
    """Read the structured source note while preserving any user-written notes."""
    for line in (recruiter.notes or "").splitlines():
        if line.startswith("RECRUITER_SOURCE:"):
            try:
                return json.loads(line[len("RECRUITER_SOURCE:"):])
            except (ValueError, TypeError):
                return {}
    return {}


def add_recruiter(
    s: Session, name: str, email: str, company: str = "", phone: str = "",
    notes: str = "", *, source_url: str = "", source_label: str = "",
    merge_existing: bool = False,
) -> m.Recruiter:
    """Create a recruiter, or optionally merge non-empty details into an existing record."""
    clean_email = validate_email(email)
    norm = normalize_email(clean_email)
    existing = s.scalar(select(m.Recruiter).where(m.Recruiter.email_normalized == norm))
    if existing:
        if not merge_existing:
            raise repo.DuplicateError(f"Recruiter {norm} already exists")
        existing.name = existing.name or (name or "").strip()
        existing.company = existing.company or (company or "").strip()
        existing.phone = existing.phone or (phone or "").strip()
        additions = [x.strip() for x in (notes, _source_note(RecruiterExtraction(
            source_url=source_url, source_label=source_label,
            confidence={"source": "provided"} if source_url or source_label else {},
        ))) if x and x.strip() != "RECRUITER_SOURCE:{}"]
        if additions:
            existing.notes = "\n".join(filter(None, [existing.notes, *additions]))
        s.flush()
        return existing
    note_parts = [notes.strip()] if notes and notes.strip() else []
    if source_url or source_label:
        note_parts.append(_source_note(RecruiterExtraction(
            source_url=source_url, source_label=source_label,
            confidence={"source": "provided"},
        )))
    return repo.create_recruiter_strict(
        s, RecruiterIn(name=(name or "").strip(), email=clean_email,
                       company=(company or "").strip(), phone=(phone or "").strip(),
                       notes="\n".join(note_parts))
    )


def import_extracted_recruiters(
    s: Session, extraction: RecruiterExtraction, *, merge_existing: bool = True
) -> list[tuple[m.Recruiter, bool]]:
    """Import every literal email found; returns (record, created) pairs."""
    results = []
    for address in extraction.emails:
        before = s.scalar(select(m.Recruiter).where(m.Recruiter.email_normalized == normalize_email(address)))
        record = add_recruiter(
            s, extraction.name, address, extraction.company,
            notes="Contact extracted from supplied source text.",
            source_url=extraction.source_url, source_label=extraction.source_label,
            merge_existing=merge_existing,
        )
        results.append((record, before is None))
    return results


def search_recruiters(s: Session, query: str = "", *, company: str = "", include_unsubscribed: bool = True) -> list[m.Recruiter]:
    rows = list(s.scalars(select(m.Recruiter).order_by(m.Recruiter.name, m.Recruiter.email)))
    ql, cl = (query or "").casefold().strip(), (company or "").casefold().strip()
    return [
        r for r in rows
        if (include_unsubscribed or not r.unsubscribed)
        and (not ql or ql in f"{r.name} {r.email} {r.company} {r.phone}".casefold())
        and (not cl or cl in (r.company or "").casefold())
    ]


def delete_recruiter(s: Session, recruiter_id: str, confirm: bool = False) -> None:
    if not confirm:
        raise PermissionError("Deletion requires explicit confirmation")
    r = s.get(m.Recruiter, recruiter_id)
    if not r:
        raise repo.NotFoundError("Recruiter not found")
    repo.log_activity(s, "recruiter.delete", "recruiter", r.id)
    s.delete(r)


__all__ = [
    "RecruiterExtraction",
    "add_recruiter",
    "delete_recruiter",
    "extract_emails",
    "extract_recruiter_details",
    "get_source_metadata",
    "import_extracted_recruiters",
    "normalize_email",
    "search_recruiters",
    "validate_email",
]
