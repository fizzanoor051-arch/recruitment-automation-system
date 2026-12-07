"""Pydantic schemas with input validation."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-']+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def validate_email(email: str) -> str:
    e = normalize_email(email)
    if not EMAIL_RE.match(e) or len(e) > 320:
        raise ValueError("Invalid email address")
    return e


class CandidateIn(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)
    email: str
    phone: str = ""
    linkedin_url: str = ""
    current_location: str = ""
    preferred_locations: list[str] = []
    relocation_preference: str = ""
    work_authorization: str = ""
    availability: str = ""
    years_experience: float = Field(default=0, ge=0, le=60)
    primary_role: str = ""
    additional_roles: list[str] = []
    skills: list[str] = []
    resume_format: str = "docx"
    employment_type: str = ""
    status: str = "active"
    customizer_key: str = "auto"

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return validate_email(v)

    @field_validator("linkedin_url")
    @classmethod
    def _li(cls, v: str) -> str:
        if v and not v.lower().startswith(("http://", "https://")):
            raise ValueError("LinkedIn URL must start with http(s)://")
        return v

    @field_validator("skills", "preferred_locations", "additional_roles")
    @classmethod
    def _clean_list(cls, v: list[str]) -> list[str]:
        seen, out = set(), []
        for item in v:
            item = item.strip()
            if item and item.lower() not in seen:
                seen.add(item.lower())
                out.append(item)
        return out


class CandidateOut(CandidateIn):
    model_config = ConfigDict(from_attributes=True)
    id: str
    created_at: Optional[datetime] = None


class RecruiterIn(BaseModel):
    name: str = ""
    email: str
    company: str = ""
    phone: str = ""
    notes: str = ""

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return validate_email(v)


class JobIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    company: str = ""
    recruiter_name: str = ""
    recruiter_email: str = ""
    description: str = ""
    location: str = ""
    employment_type: str = ""
    contract_type: str = ""
    required_skills: list[str] = []
    experience_required: str = ""
    url: str = ""
    source: str = "manual"
    date_posted: Optional[datetime] = None

    @field_validator("recruiter_email")
    @classmethod
    def _email(cls, v: str) -> str:
        return validate_email(v) if v and v.strip() else ""


class OutreachDraftIn(BaseModel):
    candidate_id: str
    recruiter_id: str
    job_id: Optional[str] = None
    subject: str
    body: str
    customization_id: Optional[str] = None
    match_score: float = 0


class MatchResult(BaseModel):
    score: int
    recommendation: str
    matched_skills: list[str]
    missing_skills: list[str]
    reasons: list[str]
    breakdown: dict[str, float]
