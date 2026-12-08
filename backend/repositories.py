
"""Data-access layer. All writes go through these functions (transaction owned by caller's Session)."""
from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend import models as m
from backend.schemas import (
    CandidateIn,
    JobIn,
    RecruiterIn,
    normalize_email,
    validate_email,
)


class DuplicateError(Exception):
    """Raised when a unique business rule would be violated."""


class NotFoundError(Exception):
    pass


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def log_activity(s: Session, action: str, entity_type: str = "", entity_id: str = "",
                 details: dict | None = None, actor: str = "admin") -> None:
    s.add(m.ActivityLog(action=action, entity_type=entity_type, entity_id=entity_id,
                        details=details or {}, actor=actor))


# ---------------- Candidates ----------------
def create_candidate(s: Session, data: CandidateIn) -> m.Candidate:
    norm = normalize_email(data.email)
    if s.scalar(select(m.Candidate).where(m.Candidate.email_normalized == norm)):
        raise DuplicateError(f"A candidate with email {norm} already exists")
    c = m.Candidate(**data.model_dump(), email_normalized=norm)
    s.add(c)
    s.flush()
    log_activity(s, "candidate.create", "candidate", c.id, {"name": c.full_name})
    return c


def update_candidate(s: Session, candidate_id: str, data: CandidateIn) -> m.Candidate:
    c = get_candidate(s, candidate_id)
    norm = normalize_email(data.email)
    other = s.scalar(select(m.Candidate).where(m.Candidate.email_normalized == norm, m.Candidate.id != candidate_id))
    if other:
        raise DuplicateError(f"Another candidate already uses {norm}")
    for k, v in data.model_dump().items():
        setattr(c, k, v)
    c.email_normalized = norm
    s.flush()
    log_activity(s, "candidate.update", "candidate", c.id)
    return c


def get_candidate(s: Session, candidate_id: str) -> m.Candidate:
    c = s.get(m.Candidate, candidate_id)
    if not c:
        raise NotFoundError("Candidate not found")
    return c


def list_candidates(s: Session, status: str | None = None) -> list[m.Candidate]:
    q = select(m.Candidate).order_by(m.Candidate.full_name)
    if status:
        q = q.where(m.Candidate.status == status)
    return list(s.scalars(q))


def delete_candidate(s: Session, candidate_id: str, confirm: bool = False) -> None:
    """Deletes candidate and all dependent data. Requires explicit confirm=True."""
    if not confirm:
        raise PermissionError("Deletion requires explicit confirmation")
    c = get_candidate(s, candidate_id)
    for r in c.resumes:  # remove stored files too
        try:
            Path(r.file_path).unlink(missing_ok=True)
        except OSError:
            pass
    log_activity(s, "candidate.delete", "candidate", c.id, {"name": c.full_name})
    s.delete(c)
    s.flush()


def candidate_history(s: Session, candidate_id: str) -> list[m.ActivityLog]:
    return list(s.scalars(select(m.ActivityLog).where(
        m.ActivityLog.entity_type == "candidate", m.ActivityLog.entity_id == candidate_id
    ).order_by(m.ActivityLog.created_at.desc())))


# ---------------- Resumes ----------------
def add_resume(s: Session, candidate_id: str, file_path: str, original_filename: str,
               assigned_role: str = "", template_id: str = "", is_default: bool = False) -> m.Resume:
    get_candidate(s, candidate_id)
    fmt = Path(file_path).suffix.lower().lstrip(".")
    r = m.Resume(candidate_id=candidate_id, file_path=file_path, original_filename=original_filename,
                 file_format=fmt, assigned_role=assigned_role, template_id=template_id, is_default=is_default)
    s.add(r)
    s.flush()
    log_activity(s, "resume.add", "candidate", candidate_id, {"file": original_filename})
    return r


def resume_for_role(s: Session, candidate_id: str, role: str) -> m.Resume | None:
    resumes = list(s.scalars(select(m.Resume).where(m.Resume.candidate_id == candidate_id)))
    for r in resumes:
        if role and r.assigned_role.lower() == role.lower():
            return r
    for r in resumes:
        if r.is_default:
            return r
    return resumes[0] if resumes else None


# ---------------- Recruiters ----------------
def get_or_create_recruiter(s: Session, data: RecruiterIn) -> tuple[m.Recruiter, bool]:
    norm = normalize_email(data.email)
    existing = s.scalar(select(m.Recruiter).where(m.Recruiter.email_normalized == norm))
    if existing:
        if data.name and not existing.name:
            existing.name = data.name
        if data.company and not existing.company:
            existing.company = data.company
        return existing, False
    r = m.Recruiter(**data.model_dump(), email_normalized=norm)
    s.add(r)
    s.flush()
    log_activity(s, "recruiter.create", "recruiter", r.id)
    return r, True


def create_recruiter_strict(s: Session, data: RecruiterIn) -> m.Recruiter:
    r, created = get_or_create_recruiter(s, data)
    if not created:
        raise DuplicateError(f"Recruiter {r.email_normalized} already exists")
    return r


def mark_unsubscribed(s: Session, recruiter_id: str) -> None:
    r = s.get(m.Recruiter, recruiter_id)
    if not r:
        raise NotFoundError("Recruiter not found")
    r.unsubscribed = True
    for o in s.scalars(select(m.OutreachRecord).where(m.OutreachRecord.recruiter_id == recruiter_id)):
        if o.status in ("draft", "approved", "sent", "delivered"):
            o.status = "unsubscribed"
    log_activity(s, "recruiter.unsubscribe", "recruiter", recruiter_id)


# ---------------- Jobs ----------------
def job_dedupe_key(title: str, company: str, url: str = "", location: str = "") -> str:
    base = url.strip().lower() if url.strip() else f"{title.strip().lower()}|{company.strip().lower()}|{location.strip().lower()}"
    return hashlib.sha256(base.encode()).hexdigest()[:32]


def add_job(s: Session, data: JobIn) -> tuple[m.JobOpportunity, bool]:
    """Returns (job, created). Existing duplicate returns (existing, False)."""
    key = job_dedupe_key(data.title, data.company, data.url, data.location)
    existing = s.scalar(select(m.JobOpportunity).where(m.JobOpportunity.dedupe_key == key))
    if existing:
        return existing, False
    recruiter_id = None
    if data.recruiter_email:
        rec, _ = get_or_create_recruiter(s, RecruiterIn(name=data.recruiter_name, email=data.recruiter_email, company=data.company))
        recruiter_id = rec.id
    job = m.JobOpportunity(
        dedupe_key=key, title=data.title, company=data.company, recruiter_id=recruiter_id,
        description=data.description, location=data.location, employment_type=data.employment_type,
        contract_type=data.contract_type, required_skills=data.required_skills,
        experience_required=data.experience_required, url=data.url, source=data.source,
        date_posted=data.date_posted)
    s.add(job)
    s.flush()
    log_activity(s, "job.create", "job", job.id, {"title": job.title})
    return job, True


# ---------------- Outreach ----------------
def outreach_dedupe_key(candidate_id: str, recruiter_id: str, job_id: str | None) -> str:
    return f"{candidate_id}:{recruiter_id}:{job_id or '-'}"


def outreach_exists(s: Session, candidate_id: str, recruiter_id: str, job_id: str | None) -> bool:
    key = outreach_dedupe_key(candidate_id, recruiter_id, job_id)
    return s.scalar(select(m.OutreachRecord.id).where(m.OutreachRecord.dedupe_key == key)) is not None


def recruiter_already_contacted(s: Session, candidate_id: str, recruiter_id: str) -> bool:
    """True if this candidate already has a SENT outreach to this recruiter (any job)."""
    return s.scalar(select(func.count()).select_from(m.OutreachRecord).where(
        m.OutreachRecord.candidate_id == candidate_id,
        m.OutreachRecord.recruiter_id == recruiter_id,
        m.OutreachRecord.status.in_(["sent", "delivered", "replied"]))) > 0


def create_outreach_draft(s: Session, candidate_id: str, recruiter_id: str, job_id: str | None,
                          subject: str, body: str, customization_id: str | None = None,
                          match_score: float = 0) -> tuple[m.OutreachRecord, m.EmailMessage]:
    rec = s.get(m.Recruiter, recruiter_id)
    if not rec:
        raise NotFoundError("Recruiter not found")
    if rec.unsubscribed:
        raise PermissionError("Recruiter has unsubscribed; outreach is blocked")
    key = outreach_dedupe_key(candidate_id, recruiter_id, job_id)
    if s.scalar(select(m.OutreachRecord.id).where(m.OutreachRecord.dedupe_key == key)):
        raise DuplicateError("Outreach for this candidate / recruiter / job already exists")
    o = m.OutreachRecord(dedupe_key=key, candidate_id=candidate_id, recruiter_id=recruiter_id,
                         job_id=job_id, customization_id=customization_id, match_score=match_score)
    s.add(o)
    try:
        s.flush()
    except IntegrityError as exc:  # race condition safety net
        raise DuplicateError("Duplicate outreach prevented by database constraint") from exc
    msg = m.EmailMessage(outreach_id=o.id, direction="outbound", kind="initial", subject=subject,
                         body=body, to_address=rec.email_normalized)
    s.add(msg)
    s.flush()
    log_activity(s, "outreach.draft", "outreach", o.id)
    return o, msg


def approve_message(s: Session, message_id: str, subject: str | None = None, body: str | None = None) -> m.EmailMessage:
    msg = s.get(m.EmailMessage, message_id)
    if not msg:
        raise NotFoundError("Message not found")
    if subject is not None:
        msg.subject = subject
    if body is not None:
        msg.body = body
    msg.approved = True
    msg.approved_at = _now()
    if msg.kind == "initial" and msg.outreach.status == "draft":
        msg.outreach.status = "approved"
    log_activity(s, "message.approve", "message", msg.id)
    return msg


def record_send_success(s: Session, message_id: str, gmail_message_id: str, gmail_thread_id: str,
                        rfc_message_id: str = "", test_mode: bool = False, from_address: str = "") -> None:
    msg = s.get(m.EmailMessage, message_id)
    msg.status = "sent"
    msg.sent_at = _now()
    msg.gmail_message_id = gmail_message_id
    msg.gmail_thread_id = gmail_thread_id
    msg.rfc_message_id = rfc_message_id
    msg.test_mode = test_mode
    msg.from_address = from_address
    o = msg.outreach
    if not test_mode and msg.kind == "initial":
        o.status = "sent"
        o.sent_at = msg.sent_at
        o.gmail_thread_id = gmail_thread_id
    log_activity(s, "message.sent", "message", msg.id, {"test_mode": test_mode})


def record_send_failure(s: Session, message_id: str, error: str) -> None:
    msg = s.get(m.EmailMessage, message_id)
    msg.status = "failed"
    msg.error = error[:2000]
    if msg.kind == "initial":
        msg.outreach.status = "failed"
    log_activity(s, "message.failed", "message", msg.id, {"error": error[:300]})


# ---------------- Resume customizations ----------------
def save_customization(s: Session, resume_id: str, job_id: str, customizer_used: str, ai_provider: str,
                       ai_output: dict, validation_report: dict, docx_path: str, pdf_path: str) -> m.ResumeCustomization:
    c = m.ResumeCustomization(resume_id=resume_id, job_id=job_id, customizer_used=customizer_used, ai_provider=ai_provider,
                              ai_output=ai_output, validation_report=validation_report,
                              output_docx_path=docx_path, output_pdf_path=pdf_path)
    s.add(c)
    s.flush()
    log_activity(s, "customization.create", "customization", c.id, {"customizer": customizer_used})
    return c


def approve_customization(s: Session, customization_id: str) -> m.ResumeCustomization:
    """Human approval gate. A customization whose validation failed can NOT be approved."""
    c = s.get(m.ResumeCustomization, customization_id)
    if not c:
        raise NotFoundError("Customization not found")
    if (c.validation_report or {}).get("rejected"):
        raise PermissionError("This version was rejected. Create a new version or regenerate before approving.")
    if not (c.validation_report or {}).get("ok", False):
        raise PermissionError("This resume failed validation and cannot be approved. Review the validation errors.")
    c.approved = True
    c.approved_at = _now()
    log_activity(s, "customization.approve", "customization", c.id)
    return c


# ---------------- Follow-ups / replies ----------------
def create_followup_draft(s: Session, outreach_id: str, subject: str, body: str,
                          rfc_message_id: str = "") -> m.EmailMessage:
    o = s.get(m.OutreachRecord, outreach_id)
    if not o:
        raise NotFoundError("Outreach not found")
    pending = s.scalar(select(m.EmailMessage).where(m.EmailMessage.outreach_id == outreach_id,
                                                    m.EmailMessage.kind == "followup",
                                                    m.EmailMessage.status.in_(["draft", "sent"])))
    if pending:
        raise DuplicateError("A follow-up already exists for this outreach")
    msg = m.EmailMessage(outreach_id=outreach_id, direction="outbound", kind="followup", subject=subject, body=body,
                         to_address=o.recruiter.email_normalized, gmail_thread_id=o.gmail_thread_id)
    s.add(msg)
    s.flush()
    s.add(m.FollowUp(outreach_id=outreach_id, due_at=_now(), status="drafted", message_id=msg.id))
    log_activity(s, "followup.draft", "outreach", outreach_id)
    return msg


def mark_replied(s: Session, outreach_id: str, replied_at: datetime, gmail_message_id: str = "",
                 gmail_thread_id: str = "", subject: str = "", body: str = "", from_address: str = "") -> bool:
    """Idempotent: returns False when this inbound message was already recorded."""
    o = s.get(m.OutreachRecord, outreach_id)
    if gmail_message_id and s.scalar(select(m.EmailMessage.id).where(m.EmailMessage.gmail_message_id == gmail_message_id,
                                                                     m.EmailMessage.direction == "inbound")):
        return False
    s.add(m.EmailMessage(outreach_id=outreach_id, direction="inbound", kind="reply", subject=subject, body=body[:20000],
                         from_address=from_address, to_address="", gmail_message_id=gmail_message_id,
                         gmail_thread_id=gmail_thread_id, status="received", sent_at=replied_at))
    if o.status in ("sent", "delivered", "approved", "failed"):
        o.status = "replied"
    o.replied_at = o.replied_at or replied_at
    for f in o.followups:
        if f.status in ("pending", "drafted"):
            f.status = "skipped"
    log_activity(s, "reply.detected", "outreach", outreach_id)
    return True


def close_outreach(s: Session, outreach_id: str) -> None:
    o = s.get(m.OutreachRecord, outreach_id)
    o.status = "closed"
    log_activity(s, "outreach.close", "outreach", outreach_id)


# ---------------- Candidate archive / primary resume ----------------
def archive_candidate(s: Session, candidate_id: str) -> m.Candidate:
    """Hide a candidate from active workflows without deleting any history."""
    c = get_candidate(s, candidate_id)
    c.status = "archived"
    log_activity(s, "candidate.archive", "candidate", c.id, {"name": c.full_name})
    s.flush()
    return c


def unarchive_candidate(s: Session, candidate_id: str) -> m.Candidate:
    c = get_candidate(s, candidate_id)
    c.status = "active"
    log_activity(s, "candidate.unarchive", "candidate", c.id, {"name": c.full_name})
    s.flush()
    return c


def set_primary_resume(s: Session, candidate_id: str, resume_id: str) -> m.Resume:
    """Make one resume the candidate's default. Other resumes (and files) are kept untouched."""
    get_candidate(s, candidate_id)
    target = s.get(m.Resume, resume_id)
    if target is None or target.candidate_id != candidate_id:
        raise NotFoundError("Resume not found for this candidate")
    for r in s.scalars(select(m.Resume).where(m.Resume.candidate_id == candidate_id)):
        r.is_default = (r.id == resume_id)
    log_activity(s, "resume.set_primary", "candidate", candidate_id, {"resume_id": resume_id, "file": target.original_filename})
    s.flush()
    return target


# ---------------- Follow-up skip / manual corrections (all audited) ----------------
def skip_followup(s: Session, outreach_id: str, reason: str) -> m.FollowUp:
    """Skip the follow-up for an outreach record. A reason is mandatory; any unsent draft is discarded (kept for audit)."""
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("A reason is required to skip a follow-up.")
    o = s.get(m.OutreachRecord, outreach_id)
    if not o:
        raise NotFoundError("Outreach not found")
    fu = next((f for f in o.followups if f.status in ("pending", "drafted")), None)
    if fu is None:
        fu = m.FollowUp(outreach_id=outreach_id, due_at=_now(), status="skipped")
        s.add(fu)
    fu.status = "skipped"
    for msg in o.messages:
        if msg.kind == "followup" and msg.status in ("draft", "failed"):
            msg.status = "discarded"
    log_activity(s, "followup.skip", "outreach", outreach_id, {"reason": reason})
    return fu


def manual_mark_replied(s: Session, outreach_id: str, note: str = "") -> None:
    """Manual correction: record a reply that sync did not detect. Leaves an audit event."""
    o = s.get(m.OutreachRecord, outreach_id)
    if not o:
        raise NotFoundError("Outreach not found")
    now = _now()
    mark_replied(s, outreach_id, now, subject="(Marked as replied manually)", body=note)
    log_activity(s, "reply.manual", "outreach", outreach_id, {"note": note})


def discard_message(s: Session, message_id: str) -> None:
    """Mark a draft as discarded without deleting it (audit history is preserved)."""
    msg = s.get(m.EmailMessage, message_id)
    if not msg:
        raise NotFoundError("Message not found")
    if msg.status == "sent":
        raise ValueError("A sent message cannot be discarded.")
    msg.status = "discarded"
    msg.approved = False
    o = msg.outreach
    if msg.kind == "initial" and o is not None and o.status in ("draft", "approved"):
        o.status = "closed"  # keeps the record (audit + duplicate guard) but removes it from the workflow
    log_activity(s, "message.discard", "message", message_id)


def outreach_history(s: Session, outreach_id: str) -> list[dict]:
    """Chronological communication + audit history for one outreach record."""
    o = s.get(m.OutreachRecord, outreach_id)
    if not o:
        raise NotFoundError("Outreach not found")
    rows = [{"when": x.sent_at or x.created_at, "type": f"{x.direction} {x.kind}", "status": x.status,
             "subject": x.subject, "detail": x.error or ("test mode" if x.test_mode else "")} for x in o.messages]
    for a in s.scalars(select(m.ActivityLog).where(m.ActivityLog.entity_id == outreach_id)):
        rows.append({"when": a.created_at, "type": "event", "status": a.action, "subject": "", "detail": str(a.details or "")})
    return sorted(rows, key=lambda r: r["when"] or datetime.min)


# ---------------- Job qualification decisions (audited) ----------------
JOB_FINAL_STATES = ("approved", "rejected")


def record_job_filter_result(s: Session, job_id: str, passed: bool, reasons: list[str]) -> m.JobOpportunity:
    """Store the filter outcome. Never overrides a manual approve/reject decision."""
    job = s.get(m.JobOpportunity, job_id)
    if not job:
        raise NotFoundError("Job not found")
    if job.status not in JOB_FINAL_STATES:
        job.status = "qualified" if passed else "filtered_out"
    log_activity(s, "job.filter", "job", job_id, {"passed": passed, "reasons": reasons})
    return job


def decide_job(s: Session, job_id: str, approve: bool, reason: str = "") -> m.JobOpportunity:
    job = s.get(m.JobOpportunity, job_id)
    if not job:
        raise NotFoundError("Job not found")
    if not approve and not (reason or "").strip():
        raise ValueError("A rejection reason is required.")
    job.status = "approved" if approve else "rejected"
    log_activity(s, "job.approve" if approve else "job.reject", "job", job_id, {"reason": reason})
    return job


def latest_job_filter_result(s: Session, job_id: str) -> dict | None:
    ev = s.scalars(select(m.ActivityLog).where(m.ActivityLog.entity_id == job_id, m.ActivityLog.action == "job.filter")
                   .order_by(m.ActivityLog.created_at.desc())).first()
    return None if ev is None else {"when": ev.created_at, **(ev.details or {})}


def reject_customization(s: Session, customization_id: str, reason: str = "") -> m.ResumeCustomization:
    """Mark a customized resume version as rejected (it also loses any earlier approval)."""
    c = s.get(m.ResumeCustomization, customization_id)
    if not c:
        raise NotFoundError("Customization not found")
    c.validation_report = {**(c.validation_report or {}), "rejected": True, "rejected_reason": reason}
    c.approved = False
    c.approved_at = None
    log_activity(s, "customization.reject", "customization", c.id, {"reason": reason})
    return c


# ---------------- Recruiter edit / history ----------------
def update_recruiter(s: Session, recruiter_id: str, name: str, email: str, company: str, phone: str, notes: str) -> m.Recruiter:
    """Edit contact details. Email is re-validated and re-normalized; a clash with another recruiter is rejected."""
    r = s.get(m.Recruiter, recruiter_id)
    if not r:
        raise NotFoundError("Recruiter not found")
    clean = validate_email(email)
    norm = normalize_email(clean)
    clash = s.scalar(select(m.Recruiter.id).where(m.Recruiter.email_normalized == norm, m.Recruiter.id != recruiter_id))
    if clash:
        raise DuplicateError(f"Another recruiter already uses {norm}")
    r.name, r.email, r.email_normalized = (name or "").strip(), clean, norm
    r.company, r.phone, r.notes = (company or "").strip(), (phone or "").strip(), notes or ""
    log_activity(s, "recruiter.update", "recruiter", recruiter_id)
    return r


def recruiter_history(s: Session, recruiter_id: str) -> dict:
    """Linked opportunities and every outreach (with its messages) for one recruiter."""
    jobs = list(s.scalars(select(m.JobOpportunity).where(m.JobOpportunity.recruiter_id == recruiter_id)))
    outs = list(s.scalars(select(m.OutreachRecord).where(m.OutreachRecord.recruiter_id == recruiter_id)
                          .order_by(m.OutreachRecord.created_at.desc())))
    return {"jobs": jobs, "outreach": outs}
