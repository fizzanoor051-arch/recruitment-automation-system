"""Personalised email generation. Uses ONLY verified candidate data; no invented claims."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from config.settings import BASE_DIR
from services.skill_extractor import canonical, extract_skills

TEMPLATE_DIR = BASE_DIR / "templates" / "email_templates"

DEFAULT_INITIAL = """Hi {recruiter_first},

I came across the {job_title} opportunity{company_clause} and believe my background is a strong fit.

{skills_sentence}{experience_sentence}

{value_sentence}

I have attached my resume tailored to this role. If it would help, I'd be glad to share my availability for a quick call.

Thank you for your time and consideration.

Best regards,
{candidate_name}{contact_block}"""

DEFAULT_FOLLOWUP = """Hi {recruiter_first},

I'm following up on my earlier note about the {job_title} role{company_clause}. I remain very interested and would be happy to share any additional information that would be useful.

Thank you again for your time.

Best regards,
{candidate_name}{contact_block}"""


@dataclass
class EmailDraft:
    subject: str
    body: str
    verified_skills_used: list[str]


def _g(o: Any, k: str, d=""):
    return o.get(k, d) if isinstance(o, dict) else getattr(o, k, d)


def _first_name(name: str) -> str:
    name = (name or "").strip()
    return name.split()[0].title() if name else "there"


def _load_template(name: str, default: str) -> str:
    p = TEMPLATE_DIR / name
    if p.exists():
        try:
            return p.read_text(encoding="utf-8")
        except OSError:
            pass
    return default


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def verified_overlap(candidate: Any, job: Any) -> list[str]:
    cand = {canonical(s).lower(): canonical(s) for s in (_g(candidate, "skills", []) or [])}
    jobskills = list(_g(job, "required_skills", []) or []) or extract_skills(f"{_g(job, 'title')} {_g(job, 'description')}")
    return [cand[canonical(s).lower()] for s in jobskills if canonical(s).lower() in cand]


def generate_initial_email(candidate: Any, recruiter: Any, job: Any, include_contact: bool = True) -> EmailDraft:
    skills = verified_overlap(candidate, job)[:6]
    years = float(_g(candidate, "years_experience", 0) or 0)
    title = _g(job, "title") or "open"
    company = _g(job, "company")
    role = _g(candidate, "primary_role") or "technology"
    skills_sentence = (f"My verified experience includes {_join(skills)}, which align directly with the requirements. "
                       if skills else f"My background as a {role} professional aligns with the role. ")
    experience_sentence = f"I bring {years:g} years of professional experience." if years >= 1 else ""
    value = (f"I focus on delivering reliable, well-tested solutions and collaborating closely with stakeholders.")
    contact = ""
    if include_contact:
        parts = [x for x in (_g(candidate, "phone"), _g(candidate, "email"), _g(candidate, "linkedin_url")) if x]
        contact = "\n" + " | ".join(parts) if parts else ""
    body = _load_template("initial.txt", DEFAULT_INITIAL).format(
        recruiter_first=_first_name(_g(recruiter, "name")), job_title=title,
        company_clause=f" at {company}" if company else "", skills_sentence=skills_sentence,
        experience_sentence=experience_sentence, value_sentence=value,
        candidate_name=_g(candidate, "full_name"), contact_block=contact)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    subject = f"{title} - {_g(candidate, 'full_name')}" + (f" ({company})" if company else "")
    return EmailDraft(subject=subject, body=body, verified_skills_used=skills)


def generate_followup_email(candidate: Any, recruiter: Any, job: Any, original_subject: str = "") -> EmailDraft:
    title = _g(job, "title") or "open"
    company = _g(job, "company")
    contact_parts = [x for x in (_g(candidate, "phone"), _g(candidate, "email")) if x]
    body = _load_template("followup.txt", DEFAULT_FOLLOWUP).format(
        recruiter_first=_first_name(_g(recruiter, "name")), job_title=title,
        company_clause=f" at {company}" if company else "", candidate_name=_g(candidate, "full_name"),
        contact_block=("\n" + " | ".join(contact_parts)) if contact_parts else "")
    subject = original_subject if original_subject.lower().startswith("re:") else f"Re: {original_subject or title}"
    return EmailDraft(subject=subject, body=re.sub(r"\n{3,}", "\n\n", body).strip(), verified_skills_used=[])


def check_email_claims(body: str, candidate: Any) -> list[str]:
    """Return problems if the (possibly user-edited) body mentions technologies the candidate has not verified."""
    allowed = {canonical(s).lower() for s in (_g(candidate, "skills", []) or [])}
    return [f"Mentions unverified skill: {s}" for s in extract_skills(body) if s.lower() not in allowed]
