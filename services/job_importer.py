"""Import jobs from CSV / JSON / manual entry and apply configurable filters."""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable

from pydantic import ValidationError

from backend.schemas import JobIn
from config.logging_config import get_logger
from services.skill_extractor import extract_skills

log = get_logger(__name__)

FIELD_ALIASES = {
    "title": ["title", "job title", "job_title", "position", "role"],
    "company": ["company", "company name", "employer", "organization"],
    "recruiter_name": ["recruiter", "recruiter name", "recruiter_name", "contact name", "contact"],
    "recruiter_email": ["recruiter email", "recruiter_email", "contact email", "email"],
    "description": ["description", "job description", "job_description", "details", "summary"],
    "location": ["location", "job location", "city", "job_location"],
    "employment_type": ["employment type", "employment_type", "type", "job type"],
    "contract_type": ["contract type", "contract_type", "contract"],
    "required_skills": ["required skills", "required_skills", "skills", "technologies"],
    "experience_required": ["experience", "experience required", "experience_required", "years of experience"],
    "url": ["url", "job url", "job_url", "link", "original url", "apply url"],
    "source": ["source"],
    "date_posted": ["date posted", "date_posted", "posted", "posted date", "date"],
}


@dataclass
class ImportReport:
    jobs: list[JobIn] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok_count(self) -> int:
        return len(self.jobs)


def _norm_key(k: str) -> str:
    return re.sub(r"\s+", " ", str(k).strip().lower().replace("-", " "))


def _parse_date(v: Any) -> datetime | None:
    if not v:
        return None
    if isinstance(v, datetime):
        return v
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ", "%b %d, %Y"):
        try:
            return datetime.strptime(str(v).strip(), fmt)
        except ValueError:
            continue
    return None


def _map_row(row: dict, default_source: str) -> dict:
    lowered = {_norm_key(k): v for k, v in row.items() if k is not None}
    out: dict[str, Any] = {}
    for field_name, aliases in FIELD_ALIASES.items():
        for a in aliases:
            if a in lowered and lowered[a] not in (None, ""):
                out[field_name] = lowered[a]
                break
    if "required_skills" in out:
        v = out["required_skills"]
        out["required_skills"] = [s.strip() for s in re.split(r"[;,|]", v) if s.strip()] if isinstance(v, str) else list(v)
    elif out.get("description") or out.get("title"):
        out["required_skills"] = extract_skills(f"{out.get('title','')} {out.get('description','')}")
    if "date_posted" in out:
        out["date_posted"] = _parse_date(out["date_posted"])
    for k in ("title", "company", "recruiter_name", "location", "employment_type", "contract_type", "url", "description", "experience_required"):
        if k in out and out[k] is not None:
            out[k] = str(out[k]).strip()
    out.setdefault("source", default_source)
    return out


def _build(rows: Iterable[dict], default_source: str) -> ImportReport:
    report = ImportReport()
    for i, row in enumerate(rows, start=1):
        try:
            report.jobs.append(JobIn(**_map_row(row, default_source)))
        except (ValidationError, ValueError, TypeError) as exc:
            report.errors.append(f"Row {i}: {str(exc).splitlines()[0] if str(exc) else 'invalid'}")
    return report


def import_csv_text(text: str, source: str = "csv_import") -> ImportReport:
    text = text.lstrip("\ufeff")
    return _build(csv.DictReader(io.StringIO(text)), source)


def import_json_text(text: str, source: str = "json_import") -> ImportReport:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        r = ImportReport()
        r.errors.append(f"Invalid JSON: {exc.msg}")
        return r
    if isinstance(data, dict):
        data = data.get("jobs") or data.get("results") or data.get("data") or [data]
    if not isinstance(data, list):
        r = ImportReport()
        r.errors.append("JSON must be a list of jobs or an object containing a 'jobs' list")
        return r
    return _build([d for d in data if isinstance(d, dict)], source)


def import_file(path: str, source: str | None = None) -> ImportReport:
    from pathlib import Path
    p = Path(path)
    text = p.read_text(encoding="utf-8-sig", errors="replace")
    if p.suffix.lower() == ".csv":
        return import_csv_text(text, source or "csv_import")
    if p.suffix.lower() == ".json":
        return import_json_text(text, source or "json_import")
    r = ImportReport()
    r.errors.append("Unsupported file type; use .csv or .json")
    return r


# ---------------- Filters ----------------
@dataclass
class JobFilters:
    usa_only: bool = False
    c2c_only: bool = False
    contract_only: bool = False
    target_titles: list[str] = field(default_factory=list)
    required_skills: list[str] = field(default_factory=list)   # job must mention ALL
    any_skills: list[str] = field(default_factory=list)        # job must mention at least one
    min_years: float | None = None
    max_years: float | None = None
    exclude_keywords: list[str] = field(default_factory=list)
    employment_types: list[str] = field(default_factory=list)


_US_HINT = re.compile(r"(?i:\b(?:usa|u\.s\.a?\.?|united states|remote(?:\s*-?\s*us)?)\b)|,\s*(?:A[LKZR]|C[AOT]|D[CE]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|O[HKR]|P[AR]|RI|S[CD]|T[NX]|UT|V[AT]|W[AIVY])\b")


def _jobtext(j: JobIn) -> str:
    return f"{j.title} {j.company} {j.description} {j.location} {j.employment_type} {j.contract_type}".lower()


def apply_filters(jobs: list[JobIn], f: JobFilters) -> list[JobIn]:
    out = []
    for j in jobs:
        text = _jobtext(j)
        if f.usa_only and not _US_HINT.search(f"{j.location} {j.description}"):
            continue
        if f.c2c_only and not re.search(r"\bc2c\b|corp[- ]to[- ]corp", text):
            continue
        if f.contract_only and not re.search(r"contract|c2c|w2|1099|\bcontractor\b", text):
            continue
        if f.target_titles and not any(t.lower() in j.title.lower() for t in f.target_titles):
            continue
        if f.employment_types and not any(e.lower() in f"{j.employment_type} {j.contract_type}".lower() for e in f.employment_types):
            continue
        if f.exclude_keywords and any(k.lower() in text for k in f.exclude_keywords):
            continue
        skills = {s.lower() for s in (j.required_skills or extract_skills(text))}
        if f.required_skills and not all(s.lower() in skills for s in f.required_skills):
            continue
        if f.any_skills and not any(s.lower() in skills for s in f.any_skills):
            continue
        if f.min_years is not None or f.max_years is not None:
            from services.skill_extractor import extract_experience_years
            yrs = extract_experience_years(j.experience_required or j.description)
            if yrs is not None:
                if f.min_years is not None and yrs < f.min_years:
                    continue
                if f.max_years is not None and yrs > f.max_years:
                    continue
        out.append(j)
    return out
