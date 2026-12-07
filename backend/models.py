"""SQLAlchemy ORM models."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (Boolean, DateTime, Float, ForeignKey, Index, Integer, JSON, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


def _uuid() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # naive UTC for SQLite/PG parity


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


class Candidate(TimestampMixin, Base):
    __tablename__ = "candidates"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    full_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320))
    email_normalized: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    phone: Mapped[str] = mapped_column(String(50), default="")
    linkedin_url: Mapped[str] = mapped_column(String(500), default="")
    current_location: Mapped[str] = mapped_column(String(200), default="")
    preferred_locations: Mapped[list] = mapped_column(JSON, default=list)
    relocation_preference: Mapped[str] = mapped_column(String(50), default="")
    work_authorization: Mapped[str] = mapped_column(String(100), default="")
    availability: Mapped[str] = mapped_column(String(100), default="")
    years_experience: Mapped[float] = mapped_column(Float, default=0)
    primary_role: Mapped[str] = mapped_column(String(100), default="")
    additional_roles: Mapped[list] = mapped_column(JSON, default=list)
    skills: Mapped[list] = mapped_column(JSON, default=list)
    resume_format: Mapped[str] = mapped_column(String(20), default="docx")
    employment_type: Mapped[str] = mapped_column(String(50), default="")
    status: Mapped[str] = mapped_column(String(30), default="active")
    customizer_key: Mapped[str] = mapped_column(String(100), default="auto")

    resumes = relationship("Resume", back_populates="candidate", cascade="all, delete-orphan")
    outreach = relationship("OutreachRecord", back_populates="candidate", cascade="all, delete-orphan")


class Recruiter(TimestampMixin, Base):
    __tablename__ = "recruiters"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200), default="")
    email: Mapped[str] = mapped_column(String(320))
    email_normalized: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    company: Mapped[str] = mapped_column(String(200), default="")
    phone: Mapped[str] = mapped_column(String(50), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    unsubscribed: Mapped[bool] = mapped_column(Boolean, default=False)


class JobOpportunity(TimestampMixin, Base):
    __tablename__ = "job_opportunities"
    __table_args__ = (UniqueConstraint("dedupe_key", name="uq_job_dedupe"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    dedupe_key: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(300))
    company: Mapped[str] = mapped_column(String(200), default="")
    recruiter_id: Mapped[str | None] = mapped_column(ForeignKey("recruiters.id", ondelete="SET NULL"), nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    location: Mapped[str] = mapped_column(String(200), default="")
    employment_type: Mapped[str] = mapped_column(String(50), default="")
    contract_type: Mapped[str] = mapped_column(String(50), default="")
    required_skills: Mapped[list] = mapped_column(JSON, default=list)
    experience_required: Mapped[str] = mapped_column(String(100), default="")
    url: Mapped[str] = mapped_column(String(1000), default="")
    source: Mapped[str] = mapped_column(String(100), default="manual")
    date_posted: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    date_discovered: Mapped[datetime] = mapped_column(DateTime, default=_now)
    status: Mapped[str] = mapped_column(String(30), default="new")

    recruiter = relationship("Recruiter")


class Resume(TimestampMixin, Base):
    __tablename__ = "resumes"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    candidate_id: Mapped[str] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"), index=True)
    file_path: Mapped[str] = mapped_column(String(1000))
    original_filename: Mapped[str] = mapped_column(String(300), default="")
    file_format: Mapped[str] = mapped_column(String(10), default="docx")
    assigned_role: Mapped[str] = mapped_column(String(100), default="")
    template_id: Mapped[str] = mapped_column(String(100), default="")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)

    candidate = relationship("Candidate", back_populates="resumes")


class ResumeCustomization(TimestampMixin, Base):
    __tablename__ = "resume_customizations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    resume_id: Mapped[str] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("job_opportunities.id", ondelete="CASCADE"), index=True)
    customizer_used: Mapped[str] = mapped_column(String(100), default="default")
    ai_provider: Mapped[str] = mapped_column(String(50), default="")
    ai_output: Mapped[dict] = mapped_column(JSON, default=dict)
    validation_report: Mapped[dict] = mapped_column(JSON, default=dict)
    output_docx_path: Mapped[str] = mapped_column(String(1000), default="")
    output_pdf_path: Mapped[str] = mapped_column(String(1000), default="")
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class OutreachRecord(TimestampMixin, Base):
    __tablename__ = "outreach_records"
    __table_args__ = (UniqueConstraint("dedupe_key", name="uq_outreach_dedupe"),
                      Index("ix_outreach_status", "status"))
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    dedupe_key: Mapped[str] = mapped_column(String(100))   # candidate:recruiter:job
    candidate_id: Mapped[str] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"), index=True)
    recruiter_id: Mapped[str] = mapped_column(ForeignKey("recruiters.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[str | None] = mapped_column(ForeignKey("job_opportunities.id", ondelete="SET NULL"), nullable=True)
    customization_id: Mapped[str | None] = mapped_column(ForeignKey("resume_customizations.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="draft")  # draft/approved/sent/delivered/replied/failed/unsubscribed/closed (follow_up_due is derived)
    match_score: Mapped[float] = mapped_column(Float, default=0)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    gmail_thread_id: Mapped[str] = mapped_column(String(100), default="")

    candidate = relationship("Candidate", back_populates="outreach")
    recruiter = relationship("Recruiter")
    job = relationship("JobOpportunity")
    messages = relationship("EmailMessage", back_populates="outreach", cascade="all, delete-orphan")
    followups = relationship("FollowUp", back_populates="outreach", cascade="all, delete-orphan")


class EmailMessage(TimestampMixin, Base):
    __tablename__ = "email_messages"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    outreach_id: Mapped[str] = mapped_column(ForeignKey("outreach_records.id", ondelete="CASCADE"), index=True)
    direction: Mapped[str] = mapped_column(String(10), default="outbound")  # outbound / inbound
    kind: Mapped[str] = mapped_column(String(20), default="initial")        # initial / followup / reply
    subject: Mapped[str] = mapped_column(String(500), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    to_address: Mapped[str] = mapped_column(String(320), default="")
    from_address: Mapped[str] = mapped_column(String(320), default="")
    rfc_message_id: Mapped[str] = mapped_column(String(500), default="")
    gmail_message_id: Mapped[str] = mapped_column(String(100), default="", index=True)
    gmail_thread_id: Mapped[str] = mapped_column(String(100), default="")
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft/sent/failed/received
    error: Mapped[str] = mapped_column(Text, default="")
    test_mode: Mapped[bool] = mapped_column(Boolean, default=False)

    outreach = relationship("OutreachRecord", back_populates="messages")


class FollowUp(TimestampMixin, Base):
    __tablename__ = "follow_ups"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    outreach_id: Mapped[str] = mapped_column(ForeignKey("outreach_records.id", ondelete="CASCADE"), index=True)
    due_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending/drafted/sent/skipped
    message_id: Mapped[str | None] = mapped_column(ForeignKey("email_messages.id", ondelete="SET NULL"), nullable=True)

    outreach = relationship("OutreachRecord", back_populates="followups")


class ActivityLog(Base):
    __tablename__ = "activity_logs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)
    actor: Mapped[str] = mapped_column(String(100), default="admin")
    action: Mapped[str] = mapped_column(String(100), index=True)
    entity_type: Mapped[str] = mapped_column(String(50), default="")
    entity_id: Mapped[str] = mapped_column(String(32), default="")
    details: Mapped[dict] = mapped_column(JSON, default=dict)


class IntegrationCredential(TimestampMixin, Base):
    """Stores ENCRYPTED secrets only (see services.secure_store). Never plaintext."""
    __tablename__ = "integration_credentials"
    __table_args__ = (UniqueConstraint("provider", "name", name="uq_integration"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    provider: Mapped[str] = mapped_column(String(50))
    name: Mapped[str] = mapped_column(String(100), default="default")
    encrypted_value: Mapped[str] = mapped_column(Text, default="")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
