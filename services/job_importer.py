
"""Robust CSV/JSON job import, normalization, validation and filtering."""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from pydantic import ValidationError

from backend.schemas import JobIn
from config.logging_config import get_logger
from config.role_config import (
    DEFAULT_EXCLUDE_KEYWORDS,
    classify_employment_type,
    is_us_location,
    normalize_text,
)
from services.skill_extractor import extract_skills

log = get_logger(__name__)

FIELD_ALIASES = {
    "title": ["title", "job title", "job_title", "position", "role", "job"],
    "company": ["company", "company name", "employer", "organization", "hiring organization"],
    "recruiter_name": ["recruiter", "recruiter name", "recruiter_name", "contact name", "contact person"],
    "recruiter_email": ["recruiter email", "recruiter_email", "contact email", "email", "email address"],
    "description": ["description", "job description", "job_description", "details", "summary", "content", "post text"],
    "location": ["location", "job location", "city", "job_location", "work location"],
    "employment_type": ["employment type", "employment_type", "type", "job type", "schedule"],
    "contract_type": ["contract type", "contract_type", "contract", "engagement type"],
    "required_skills": ["required skills", "required_skills", "skills", "technologies", "tech stack"],
    "experience_required": ["experience", "experience required", "experience_required", "years of experience"],
    "url": ["url", "job url", "job_url", "link", "original url", "apply url", "post url", "source url"],
    "source": ["source", "source name", "platform"],
    "date_posted": ["date posted", "date_posted", "posted", "posted date", "date", "created_at", "published_at", "published", "post date"],
}


@dataclass
class ImportReport:
    jobs: list[JobIn] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    total_rows: int = 0

    @property
    def ok_count(self) -> int:
        return len(self.jobs)

    @property
    def error_count(self) -> int:
        return len(self.errors)


def _norm_key(key: Any) -> str:
    return re.sub(r"\s+", " ", str(key).strip().lower().replace("-", " ").replace("_", " "))


def _parse_date(value: Any) -> datetime | None:
    """Parse common ISO, epoch, and human-readable timestamps into UTC-naive datetime."""
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)) or (isinstance(value, str) and value.strip().isdigit() and len(value.strip()) >= 10):
        try:
            number = float(value)
            if number > 10_000_000_000:  # milliseconds
                number /= 1000
            dt = datetime.fromtimestamp(number, tz=timezone.utc)
        except (ValueError, OverflowError, OSError):
            return None
    else:
        raw = str(value).strip()
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            dt = None
            for fmt in (
                "%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%dT%H:%M:%SZ", "%b %d, %Y",
                "%B %d, %Y", "%b %d %Y",
            ):
                try:
                    dt = datetime.strptime(raw, fmt)
                    break
                except ValueError:
                    continue
            if dt is None:
                return None

    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _split_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        items = value
    else:
        items = re.split(r"[;,|\n]", str(value))
    output: list[str] = []
    seen: set[str] = set()
    for item in items:
        cleaned = str(item).strip()
        key = normalize_text(cleaned)
        if cleaned and key not in seen:
            seen.add(key)
            output.append(cleaned)
    return output


def _map_row(row: dict, default_source: str) -> dict:
    lowered = {_norm_key(k): v for k, v in row.items() if k is not None}
    out: dict[str, Any] = {}

    for field_name, aliases in FIELD_ALIASES.items():
        for alias in aliases:
            key = _norm_key(alias)
            if key in lowered and lowered[key] not in (None, ""):
                out[field_name] = lowered[key]
                break

    # Support nested JSON structures commonly returned by job APIs.
    if "company" not in out and isinstance(row.get("hiringOrganization"), dict):
        out["company"] = row["hiringOrganization"].get("name", "")
    if "title" not in out and row.get("position"):
        out["title"] = row["position"]
    if "date_posted" not in out:
        for key in ("datePosted", "publishedAt", "createdAt", "postedAt"):
            if row.get(key):
                out["date_posted"] = row[key]
                break
    if "description" not in out and row.get("descriptionText"):
        out["description"] = row["descriptionText"]

    if "required_skills" in out:
        out["required_skills"] = _split_list(out["required_skills"])
    else:
        out["required_skills"] = extract_skills(
            f"{out.get('title', '')} {out.get('description', '')}"
        )

    if "date_posted" in out:
        parsed = _parse_date(out["date_posted"])
        if parsed is None:
            out.pop("date_posted", None)
        else:
            out["date_posted"] = parsed

    for name in (
        "title", "company", "recruiter_name", "recruiter_email", "location",
        "employment_type", "contract_type", "url", "description",
        "experience_required", "source",
    ):
        if name in out and out[name] is not None:
            out[name] = str(out[name]).strip()

    # Infer contract labels only from explicit text, never from assumptions.
    combined = f"{out.get('employment_type', '')} {out.get('contract_type', '')} {out.get('description', '')}"
    labels = classify_employment_type(combined)
    if labels:
        existing = normalize_text(f"{out.get('employment_type', '')} {out.get('contract_type', '')}")
        if "c2c" in labels and "c2c" not in existing:
            out["contract_type"] = (out.get("contract_type", "") + " C2C").strip()
        if "w2" in labels and "w2" not in existing:
            out["employment_type"] = (out.get("employment_type", "") + " W2").strip()

    out.setdefault("source", default_source)
    return out


def _build(rows: Iterable[dict], default_source: str) -> ImportReport:
    report = ImportReport()
    for index, row in enumerate(rows, start=1):
        report.total_rows += 1
        if not isinstance(row, dict):
            report.errors.append(f"Row {index}: expected a JSON object or CSV row")
            continue
        try:
            mapped = _map_row(row, default_source)
            if not mapped.get("title"):
                raise ValueError("job title is missing")
            report.jobs.append(JobIn(**mapped))
        except (ValidationError, ValueError, TypeError) as exc:
            message = str(exc).splitlines()[0] if str(exc) else "invalid row"
            report.errors.append(f"Row {index}: {message}")
    return report


def import_csv_text(text: str, source: str = "csv_import") -> ImportReport:
    """Import jobs from CSV text, including UTF-8 BOM exports."""
    report = ImportReport()
    try:
        reader = csv.DictReader(io.StringIO((text or "").lstrip("\ufeff")))
        if not reader.fieldnames:
            report.errors.append("CSV is empty or has no header row")
            return report
        return _build(reader, source)
    except csv.Error as exc:
        report.errors.append(f"CSV parsing failed: {exc}")
        return report


def import_json_text(text: str, source: str = "json_import") -> ImportReport:
    """Import a JSON array or common API envelopes: jobs, results, data."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        report = ImportReport()
        report.errors.append(f"Invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}")
        return report

    if isinstance(data, dict):
        for key in ("jobs", "results", "data", "items"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
        else:
            data = [data]

    if not isinstance(data, list):
        report = ImportReport()
        report.errors.append("JSON must be a list or an object containing a jobs/results/data list")
        return report
    return _build(data, source)


def import_file(path: str, source: str | None = None) -> ImportReport:
    from pathlib import Path

    file_path = Path(path)
    try:
        content = file_path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        report = ImportReport()
        report.errors.append(f"Could not read import file: {exc}")
        return report

    suffix = file_path.suffix.lower()
    if suffix == ".csv":
        return import_csv_text(content, source or "csv_import")
    if suffix == ".json":
        return import_json_text(content, source or "json_import")

    report = ImportReport()
    report.errors.append("Unsupported file type; use .csv or .json")
    return report


@dataclass
class JobFilters:
    """Composable job filters; old dashboard arguments remain backward-compatible."""
    usa_only: bool = False
    c2c_only: bool = False
    contract_only: bool = False
    target_titles: list[str] = field(default_factory=list)
    required_skills: list[str] = field(default_factory=list)  # all required
    any_skills: list[str] = field(default_factory=list)        # at least one required
    min_years: float | None = None
    max_years: float | None = None
    exclude_keywords: list[str] = field(default_factory=list)
    employment_types: list[str] = field(default_factory=list)

    # Additional assessment filters.
    w2_only: bool = False
    full_time_only: bool = False
    hotlist_only: bool = False
    keywords_any: list[str] = field(default_factory=list)
    keywords_all: list[str] = field(default_factory=list)
    posted_within_hours: int | None = None
    require_posted_date: bool = False
    require_us_location: bool = False
    require_recruiter_email: bool = False


def _jobtext(job: JobIn) -> str:
    return normalize_text(" ".join((
        job.title or "", job.company or "", job.description or "",
        job.location or "", job.employment_type or "", job.contract_type or "",
        job.experience_required or "", " ".join(job.required_skills or []),
    )))


def _date_is_recent(posted: datetime | None, hours: int, now: datetime | None = None) -> bool:
    if posted is None:
        return False
    current = now or datetime.now(timezone.utc).replace(tzinfo=None)
    if current.tzinfo is not None:
        current = current.astimezone(timezone.utc).replace(tzinfo=None)
    if posted.tzinfo is not None:
        posted = posted.astimezone(timezone.utc).replace(tzinfo=None)
    age = current - posted
    return timedelta(0) <= age <= timedelta(hours=hours)


def apply_filters(
    jobs: list[JobIn],
    filters: JobFilters,
    *,
    now: datetime | None = None,
) -> list[JobIn]:
    """Apply deterministic filters. Missing posting dates fail a strict recency filter."""
    kept: list[JobIn] = []
    excludes = [normalize_text(x) for x in (filters.exclude_keywords or [])]
    excludes.extend(normalize_text(x) for x in DEFAULT_EXCLUDE_KEYWORDS)
    target_titles = [normalize_text(x) for x in (filters.target_titles or [])]
    required_skills = [normalize_text(x) for x in (filters.required_skills or [])]
    any_skills = [normalize_text(x) for x in (filters.any_skills or [])]
    any_keywords = [normalize_text(x) for x in (filters.keywords_any or [])]
    all_keywords = [normalize_text(x) for x in (filters.keywords_all or [])]
    employment_types = [normalize_text(x) for x in (filters.employment_types or [])]

    for job in jobs:
        text = _jobtext(job)
        title = normalize_text(job.title)
        location_and_description = f"{job.location or ''} {job.description or ''}"

        if (filters.usa_only or filters.require_us_location) and not is_us_location(
            job.location or "", job.description or ""
        ):
            continue

        labels = classify_employment_type(
            f"{job.employment_type or ''} {job.contract_type or ''} {job.description or ''}"
        )
        if filters.c2c_only and "C2C" not in labels:
            continue
        if filters.w2_only and "W2" not in labels:
            continue
        if filters.contract_only and not ({"CONTRACT", "C2C", "W2", "1099"} & set(labels)):
            continue
        if filters.full_time_only and "FULL_TIME" not in labels:
            continue
        if filters.hotlist_only and "hotlist" not in text:
            continue

        if target_titles and not any(term in title for term in target_titles):
            continue
        if employment_types and not any(term in text for term in employment_types):
            continue
        if any_keywords and not any(term in text for term in any_keywords):
            continue
        if all_keywords and not all(term in text for term in all_keywords):
            continue
        if any(term and term in text for term in excludes):
            continue

        skills = {normalize_text(skill) for skill in (job.required_skills or extract_skills(text))}
        if required_skills and not all(skill in skills or skill in text for skill in required_skills):
            continue
        if any_skills and not any(skill in skills or skill in text for skill in any_skills):
            continue

        if filters.min_years is not None or filters.max_years is not None:
            from services.skill_extractor import extract_experience_years
            years = extract_experience_years(job.experience_required or job.description or "")
            if years is None:
                continue
            if filters.min_years is not None and years < filters.min_years:
                continue
            if filters.max_years is not None and years > filters.max_years:
                continue

        if filters.posted_within_hours is not None:
            if not _date_is_recent(job.date_posted, filters.posted_within_hours, now):
                continue
        elif filters.require_posted_date and job.date_posted is None:
            continue

        if filters.require_recruiter_email and not (job.recruiter_email or "").strip():
            continue

        kept.append(job)

    return kept


def assessment_filters(now_hours: int = 24) -> JobFilters:
    """Ready-to-use strict filter preset for the internship assessment."""
    return JobFilters(
        usa_only=True,
        contract_only=False,
        target_titles=["java developer", "java engineer"],
        keywords_any=[
            "java developer c2c", "bench", "sales", "w2",
            "full-time", "full time", "hotlist",
        ],
        posted_within_hours=now_hours,
        require_posted_date=True,
        require_us_location=True,
    )
