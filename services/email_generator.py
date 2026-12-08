"""Personalized, reviewable outreach drafts based on verified candidate data.

JPIT's exact supplied wording was not present in the project archive. The built-in
copy is therefore a clearly generic fallback; place the approved wording in
templates/email_templates/initial.txt and followup.txt to override it.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from string import Formatter
from typing import Any

from config.settings import BASE_DIR
from services.skill_extractor import canonical, extract_skills
from integrations.ai_manager import AIManager, NoAIProviderError
from config.logging_config import get_logger

log = get_logger(__name__)

TEMPLATE_DIR = BASE_DIR / "templates" / "email_templates"

DEFAULT_INITIAL = """Hi {recruiter_first},

I came across the {job_title} opportunity{company_clause} and wanted to introduce myself.

{skills_sentence}{experience_sentence}

{value_sentence}

I have attached my resume tailored to this role. If it would help, I'd be glad to share my availability for a quick call.

Thank you for your time and consideration.

Best regards,
{candidate_name}{contact_block}"""

DEFAULT_FOLLOWUP = """Hi {recruiter_first},

I am following up on my earlier message regarding the {job_title} opportunity{company_clause}. I would be happy to provide any additional information if the role is still open.

Thank you for your time.

Best regards,
{candidate_name}{contact_block}"""

INITIAL_REQUIRED = {"recruiter_first", "job_title", "company_clause", "skills_sentence",
                    "experience_sentence", "value_sentence", "candidate_name", "contact_block"}
FOLLOWUP_REQUIRED = {"recruiter_first", "job_title", "company_clause", "candidate_name", "contact_block"}


@dataclass
class EmailDraft:
    subject: str
    body: str
    verified_skills_used: list[str]
    ai_provider: str = "template"


def _g(obj: Any, key: str, default: Any = "") -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _first_name(name: str) -> str:
    cleaned = re.sub(r"\s+", " ", (name or "").strip())
    return cleaned.split()[0].title() if cleaned else "there"


def _join(items: list[str]) -> str:
    if len(items) < 2:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _load_template(filename: str, fallback: str) -> str:
    path = TEMPLATE_DIR / filename
    if not path.is_file():
        return fallback
    try:
        content = path.read_text(encoding="utf-8").strip()
        return content or fallback
    except OSError:
        return fallback


def _validate_template(template: str, required: set[str]) -> None:
    try:
        fields = {field for _, field, _, _ in Formatter().parse(template) if field}
    except ValueError as exc:
        raise ValueError(f"Invalid email template syntax: {exc}") from exc
    unknown = fields - required
    missing = required - fields
    if unknown:
        raise ValueError(f"Unsupported template placeholders: {', '.join(sorted(unknown))}")
    if missing:
        raise ValueError(f"Template is missing required placeholders: {', '.join(sorted(missing))}")


def verified_overlap(candidate: Any, job: Any) -> list[str]:
    candidate_skills = {
        canonical(str(skill)).casefold(): canonical(str(skill))
        for skill in (_g(candidate, "skills", []) or []) if canonical(str(skill))
    }
    required = list(_g(job, "required_skills", []) or [])
    if not required:
        required = extract_skills(f"{_g(job, 'title')} {_g(job, 'description')}")
    output, seen = [], set()
    for skill in required:
        normalized = canonical(str(skill)).casefold()
        if normalized in candidate_skills and normalized not in seen:
            output.append(candidate_skills[normalized])
            seen.add(normalized)
    return output


def _contact_block(candidate: Any, include_contact: bool) -> str:
    if not include_contact:
        return ""
    values = []
    for field in ("phone", "email", "linkedin_url"):
        value = _g(candidate, field, "")
        if value and str(value).strip():
            values.append(str(value).strip())
    return "\n" + " | ".join(values) if values else ""


def _subject(title: str, candidate_name: str, company: str) -> str:
    parts = [title or "Professional opportunity"]
    if candidate_name:
        parts.append(candidate_name)
    subject = " - ".join(parts)
    return f"{subject} ({company})" if company else subject


EMAIL_AI_SYSTEM = """You write concise, professional recruiter outreach emails.
Use ONLY facts in the supplied candidate and job data. Never invent experience, achievements, employers, certifications, availability, location, work authorization, rates, or skills. Mention only verified skills supplied in verified_skills. Do not claim a resume is attached unless attachment_available is true. Return JSON only: {\"subject\":\"...\",\"body\":\"...\"}. Keep the body under 170 words and use a natural, respectful tone."""


def _ai_email(manager: AIManager | None, candidate: Any, recruiter: Any, job: Any,
              fallback_subject: str, fallback_body: str, kind: str,
              attachment_available: bool = False, original_subject: str = "") -> tuple[str, str, str]:
    if manager is None:
        return fallback_subject, fallback_body, "template"
    payload = {
        "email_type": kind,
        "candidate": {
            "full_name": str(_g(candidate, "full_name") or ""),
            "primary_role": str(_g(candidate, "primary_role") or ""),
            "years_experience": _g(candidate, "years_experience", 0),
            "verified_skills": list(_g(candidate, "skills", []) or []),
        },
        "recruiter": {"name": str(_g(recruiter, "name") or ""), "company": str(_g(recruiter, "company") or "")},
        "job": {"title": str(_g(job, "title") or ""), "company": str(_g(job, "company") or ""),
                "required_skills": list(_g(job, "required_skills", []) or [])},
        "attachment_available": bool(attachment_available),
        "original_subject": original_subject,
        "fallback_draft": fallback_body,
    }
    try:
        result = manager.generate_json(EMAIL_AI_SYSTEM, json.dumps(payload, ensure_ascii=False))
        subject = str(result.data.get("subject") or fallback_subject).strip()[:500]
        body = str(result.data.get("body") or "").strip()
        if not body or len(body) > 12000 or "{" in body or "}" in body:
            raise ValueError("AI email body was empty or malformed")
        problems = check_email_claims(body, candidate)
        if problems:
            raise ValueError("AI draft included unsupported skill claims: " + "; ".join(problems))
        if not attachment_available and re.search(r"\b(attached|attachment)\b", body, re.I):
            raise ValueError("AI draft claims an attachment that is not available")
        if kind == "followup" and original_subject:
            subject = original_subject if original_subject.casefold().startswith("re:") else f"Re: {original_subject}"
        return subject, body, result.provider
    except (NoAIProviderError, ValueError, TypeError, KeyError) as exc:
        log.warning("AI %s email generation unavailable; using verified template: %s", kind, exc)
        return fallback_subject, fallback_body, "template (AI fallback)"


def generate_initial_email(
    candidate: Any, recruiter: Any, job: Any, include_contact: bool = True,
    *, template_text: str | None = None, ai_manager: AIManager | None = None,
    attachment_available: bool = True,
) -> EmailDraft:
    candidate_name = str(_g(candidate, "full_name") or "").strip()
    if not candidate_name:
        raise ValueError("Candidate full name is required before generating an email.")
    title = str(_g(job, "title") or "open role").strip()
    company = str(_g(job, "company") or "").strip()
    skills = verified_overlap(candidate, job)[:6]
    years_raw = _g(candidate, "years_experience", 0)
    try:
        years = max(0.0, float(years_raw or 0))
    except (TypeError, ValueError):
        years = 0.0
    role = str(_g(candidate, "primary_role") or "technology").strip()
    skills_sentence = (
        f"My verified skills include {_join(skills)}, which overlap with the role requirements. "
        if skills else
        f"My background is in {role}; I would be glad to discuss how it relates to the role. "
    )
    # Only describe years when the candidate record explicitly contains a positive value.
    experience_sentence = (
    f"I bring {years:g} years of professional experience."
    if years >= 1 else ""
)
    value_sentence = "I focus on building reliable solutions and communicating clearly throughout delivery."
    values = {
        "recruiter_first": _first_name(str(_g(recruiter, "name") or "")),
        "job_title": title,
        "company_clause": f" at {company}" if company else "",
        "skills_sentence": skills_sentence,
        "experience_sentence": experience_sentence,
        "value_sentence": value_sentence,
        "candidate_name": candidate_name,
        "contact_block": _contact_block(candidate, include_contact),
    }
    template = template_text.strip() if template_text is not None else _load_template("initial.txt", DEFAULT_INITIAL)
    _validate_template(template, INITIAL_REQUIRED)
    body = template.format(**values)
    if not attachment_available:
        body = re.sub(r"(?im)^I have attached my resume tailored to this role\.?\s*",
                      "I would be glad to share my resume tailored to this role.\n", body)
    body = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", body).strip()
    subject = _subject(title, candidate_name, company)
    subject, body, provider = _ai_email(ai_manager, candidate, recruiter, job, subject, body, "initial", attachment_available)
    return EmailDraft(subject, body, skills, provider)


def generate_followup_email(
    candidate: Any, recruiter: Any, job: Any, original_subject: str = "",
    *, template_text: str | None = None, ai_manager: AIManager | None = None,
) -> EmailDraft:
    candidate_name = str(_g(candidate, "full_name") or "").strip()
    if not candidate_name:
        raise ValueError("Candidate full name is required before generating a follow-up.")
    title = str(_g(job, "title") or "open role").strip()
    company = str(_g(job, "company") or "").strip()
    values = {
        "recruiter_first": _first_name(str(_g(recruiter, "name") or "")),
        "job_title": title,
        "company_clause": f" at {company}" if company else "",
        "candidate_name": candidate_name,
        "contact_block": _contact_block(candidate, True),
    }
    template = template_text.strip() if template_text is not None else _load_template("followup.txt", DEFAULT_FOLLOWUP)
    _validate_template(template, FOLLOWUP_REQUIRED)
    body = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", template.format(**values)).strip()
    original = (original_subject or "").strip()
    subject = original if original.casefold().startswith("re:") else f"Re: {original or _subject(title, candidate_name, company)}"
    subject, body, provider = _ai_email(ai_manager, candidate, recruiter, job, subject, body, "followup", False, original)
    return EmailDraft(subject, body, [], provider)


def check_email_claims(body: str, candidate: Any) -> list[str]:
    """Flag technologies in an edited draft that are absent from the candidate's verified skills."""
    allowed = {canonical(str(skill)).casefold() for skill in (_g(candidate, "skills", []) or [])}
    return [
        f"Mentions unverified skill: {skill}"
        for skill in extract_skills(body)
        if canonical(skill).casefold() not in allowed
    ]


__all__ = [
    "EmailDraft",
    "check_email_claims",
    "generate_followup_email",
    "generate_initial_email",
    "verified_overlap",
]
