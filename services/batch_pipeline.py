"""Approval-safe batch draft preparation for imported/authorized job sources.

This service never sends email. It only creates editable, unapproved drafts for
active candidates and manually approved jobs with an explicitly published recruiter email.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import models as m
from backend import repositories as repo
from integrations.ai_manager import AIManager
from services.email_generator import check_email_claims, generate_initial_email
from services.job_matcher import match_candidate_to_job


@dataclass
class BatchDraftReport:
    considered: int = 0
    created: int = 0
    eligible: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    created_ids: list[str] = field(default_factory=list)


def prepare_batch_drafts(
    session: Session,
    *,
    min_match_score: int = 40,
    ai_manager: AIManager | None = None,
    dry_run: bool = True,
) -> BatchDraftReport:
    """Preview or create unapproved drafts; never sends or approves anything."""
    if not 0 <= min_match_score <= 100:
        raise ValueError("min_match_score must be between 0 and 100")

    report = BatchDraftReport()
    candidates = repo.list_candidates(session, "active")
    jobs = list(session.scalars(
        select(m.JobOpportunity).where(m.JobOpportunity.status == "approved")
        .order_by(m.JobOpportunity.date_discovered.desc())
    ))

    for job in jobs:
        recruiter = job.recruiter
        if recruiter is None or not recruiter.email or recruiter.unsubscribed:
            report.skipped += len(candidates)
            continue
        for candidate in candidates:
            report.considered += 1
            try:
                if repo.outreach_exists(session, candidate.id, recruiter.id, job.id):
                    report.skipped += 1
                    continue
                match = match_candidate_to_job(candidate, job)
                if match.score < min_match_score:
                    report.skipped += 1
                    continue

                customization = session.scalar(
                    select(m.ResumeCustomization)
                    .join(m.Resume, m.ResumeCustomization.resume_id == m.Resume.id)
                    .where(
                        m.Resume.candidate_id == candidate.id,
                        m.ResumeCustomization.job_id == job.id,
                        m.ResumeCustomization.approved.is_(True),
                    )
                    .order_by(m.ResumeCustomization.created_at.desc())
                )
                attachment_path = ""
                if customization:
                    attachment_path = customization.output_pdf_path or customization.output_docx_path
                attachment_available = bool(attachment_path and Path(attachment_path).is_file())
                draft = generate_initial_email(
                    candidate, recruiter, job,
                    ai_manager=ai_manager if not dry_run else None,
                    attachment_available=attachment_available,
                )
                claims = check_email_claims(draft.body, candidate)
                if claims:
                    report.errors.append(
                        f"{candidate.full_name} / {job.title}: unsupported claims: {'; '.join(claims)}"
                    )
                    report.skipped += 1
                    continue
                report.eligible += 1
                if not dry_run:
                    with session.begin_nested():
                        _, message = repo.create_outreach_draft(
                            session, candidate.id, recruiter.id, job.id,
                            draft.subject, draft.body,
                            customization.id if attachment_available and customization else None,
                            match.score,
                        )
                    report.created += 1
                    report.created_ids.append(message.id)
            except Exception as exc:  # noqa: BLE001 - report row failures without losing the rest of the batch
                report.errors.append(f"{candidate.full_name} / {job.title}: {type(exc).__name__}: {exc}")
                report.skipped += 1

    return report
