"""Transparent job qualification: returns EVERY reason a job fails (or passes) the active filters.

Duck-typed: `job` needs title/company/description/location/employment_type/contract_type/required_skills/
experience_required/date_posted/recruiter_email; `filters` needs the JobFilters fields. Semantics mirror
services.job_importer.apply_filters (a job passes here exactly when apply_filters keeps it).
"""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from config.role_config import (
    DEFAULT_EXCLUDE_KEYWORDS,
    classify_employment_type,
    is_us_location,
    normalize_text,
)
from services.skill_extractor import extract_experience_years, extract_skills

NON_US_TERMS = ["india", "canada", "toronto", "united kingdom", " uk", "london", "pakistan", "germany", "australia",
                "philippines", "mexico", "brazil", "singapore", "dubai", "uae", "ireland", "netherlands", "poland"]


# Candidate-marketing / bench-sales posts are always rejected (they advertise a person, not a role).
BENCH_MARKETING_PATTERNS = ["bench sales", "on bench", "available consultant", "consultant available", "hotlist", "hot list",
                            "available for c2c", "looking for c2c", "looking for c2c job", "h1b transfer", "bench consultant"]


def bench_marketing_hits(text: str) -> list[str]:
    t = normalize_text(text)
    return [p for p in BENCH_MARKETING_PATTERNS if p in t]


def location_verdict(location: str, description: str = "") -> str:
    """'us' (US evidence), 'non_us' (clear non-US location, no US evidence) or 'unknown'."""
    if is_us_location(location or "", description or ""):
        return "us"
    loc = f" {normalize_text(location)} "
    if any(re.search(rf"\b{re.escape(t.strip())}\b", loc) for t in NON_US_TERMS):
        return "non_us"
    return "unknown"


def _utc_naive(d: datetime | None) -> datetime | None:
    if d is None:
        return None
    return d.astimezone(UTC).replace(tzinfo=None) if d.tzinfo else d


def evaluate_job(job: Any, filters: Any, now: datetime | None = None) -> tuple[bool, list[str]]:
    g = lambda o, k, d=None: getattr(o, k, d) if not isinstance(o, dict) else o.get(k, d)
    reasons: list[str] = []
    text = normalize_text(" ".join(str(x or "") for x in (
        g(job, "title"), g(job, "company"), g(job, "description"), g(job, "location"), g(job, "employment_type"),
        g(job, "contract_type"), g(job, "experience_required"), " ".join(g(job, "required_skills", []) or []))))
    title = normalize_text(g(job, "title"))
    labels = set(classify_employment_type(f"{g(job, 'employment_type', '')} {g(job, 'contract_type', '')} {g(job, 'description', '')}"))

    if g(filters, "usa_only") or g(filters, "require_us_location"):
        verdict = location_verdict(g(job, "location", ""), g(job, "description", ""))
        if verdict == "non_us":
            reasons.append(f"Non-US location: {g(job, 'location', '') or 'unspecified'}")
        elif verdict == "unknown":
            reasons.append("No evidence of a US location (location unknown, not confirmed non-US)")
    if g(filters, "c2c_only") and "C2C" not in labels:
        reasons.append("Not marked C2C / Corp-to-Corp")
    if g(filters, "w2_only") and "W2" not in labels:
        reasons.append("Not marked W2")
    if g(filters, "contract_only") and not ({"CONTRACT", "C2C", "W2", "1099"} & labels):
        reasons.append("Not a contract opportunity")
    if g(filters, "full_time_only") and "FULL_TIME" not in labels:
        reasons.append("Not full-time")
    targets = [normalize_text(x) for x in (g(filters, "target_titles") or [])]
    if targets and not any(t in title for t in targets):
        reasons.append("Title does not match any target role")
    kw_any = [normalize_text(x) for x in (g(filters, "keywords_any") or [])]
    if kw_any and not any(t in text for t in kw_any):
        reasons.append("None of the required keywords were found")
    kw_all = [normalize_text(x) for x in (g(filters, "keywords_all") or [])]
    missing_kw = [t for t in kw_all if t not in text]
    if missing_kw:
        reasons.append("Missing required keywords: " + ", ".join(missing_kw))
    excludes = [normalize_text(x) for x in (g(filters, "exclude_keywords") or [])] + [normalize_text(x) for x in DEFAULT_EXCLUDE_KEYWORDS]
    hit = sorted({t for t in excludes if t and t in text})
    if hit:
        reasons.append("Excluded keyword(s) present: " + ", ".join(hit))
    bench = bench_marketing_hits(text)
    if bench:
        reasons.append("Looks like bench/candidate marketing: " + ", ".join(bench))
    skills = {normalize_text(s) for s in (g(job, "required_skills") or extract_skills(text))}
    req = [normalize_text(x) for x in (g(filters, "required_skills") or [])]
    miss = [s for s in req if not (s in skills or s in text)]
    if miss:
        reasons.append("Missing required skills: " + ", ".join(miss))
    any_s = [normalize_text(x) for x in (g(filters, "any_skills") or [])]
    if any_s and not any(s in skills or s in text for s in any_s):
        reasons.append("None of the 'any of' skills found")
    lo, hi = g(filters, "min_years"), g(filters, "max_years")
    if lo is not None or hi is not None:
        yrs = extract_experience_years(g(job, "experience_required", "") or g(job, "description", "") or "")
        if yrs is None:
            reasons.append("Experience requirement not stated")
        else:
            if lo is not None and yrs < lo:
                reasons.append(f"Requires {yrs:g} years (< minimum {lo:g})")
            if hi is not None and yrs > hi:
                reasons.append(f"Requires {yrs:g} years (> maximum {hi:g})")
    hours = g(filters, "posted_within_hours")
    posted = _utc_naive(g(job, "date_posted"))
    if hours is not None:
        cur = _utc_naive(now) or datetime.now(UTC).replace(tzinfo=None)
        if posted is None:
            reasons.append("Publication date unknown, so it cannot be verified as recent")
        elif not (timedelta(0) <= cur - posted <= timedelta(hours=hours)):
            reasons.append(f"Posted more than {hours} hours ago (or in the future): {posted:%Y-%m-%d %H:%M} UTC")
    elif g(filters, "require_posted_date") and posted is None:
        reasons.append("Publication date missing")
    if g(filters, "require_recruiter_email") and not (g(job, "recruiter_email", "") or "").strip():
        reasons.append("No explicitly published recruiter email")
    return (not reasons), reasons


def filters_from_settings(values: dict) -> SimpleNamespace:
    """Build the filter object from the saved Settings page values (services.app_settings.load())."""
    return SimpleNamespace(
        usa_only=bool(values.get("filter_usa_only")), require_us_location=bool(values.get("filter_usa_only")),
        c2c_only=bool(values.get("filter_c2c_only")), contract_only=bool(values.get("filter_contract_only")),
        w2_only=False, full_time_only=False, hotlist_only=False,
        target_titles=list(values.get("filter_target_roles") or []), required_skills=list(values.get("filter_required_skills") or []),
        any_skills=[], keywords_any=[], keywords_all=[], employment_types=[],
        exclude_keywords=list(values.get("filter_excluded_keywords") or []),
        min_years=(values.get("filter_min_experience") or None), max_years=values.get("filter_max_experience"),
        posted_within_hours=24 if values.get("filter_last_24h") else None, require_posted_date=bool(values.get("filter_last_24h")),
        require_recruiter_email=bool(values.get("filter_require_recruiter_email")))
