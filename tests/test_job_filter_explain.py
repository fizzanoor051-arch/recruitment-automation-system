from datetime import datetime, timedelta
from types import SimpleNamespace

from services.job_filter_explain import (
    evaluate_job,
    filters_from_settings,
    location_verdict,
)

NOW = datetime(2026, 12, 7, 12, 0)


def _job(**kw):
    base = {
        "title": "Java Developer",
        "company": "Acme",
        "description": "Java Spring Boot C2C contract role in Dallas, TX",
        "location": "Dallas, TX",
        "employment_type": "C2C",
        "contract_type": "Contract",
        "required_skills": ["Java", "Spring Boot"],
        "experience_required": "5+ years",
        "date_posted": NOW - timedelta(hours=3),
        "recruiter_email": "r@acme.com",
    }
    base.update(kw)
    return SimpleNamespace(**base)


def _f(**kw):
    base = {
        "usa_only": True,
        "require_us_location": True,
        "c2c_only": True,
        "contract_only": True,
        "w2_only": False,
        "full_time_only": False,
        "target_titles": ["java"],
        "required_skills": [],
        "any_skills": [],
        "keywords_any": [],
        "keywords_all": [],
        "exclude_keywords": [],
        "min_years": None,
        "max_years": None,
        "posted_within_hours": 24,
        "require_posted_date": True,
        "require_recruiter_email": True,
    }
    base.update(kw)
    return SimpleNamespace(**base)


def test_good_job_passes():
    ok, reasons = evaluate_job(_job(), _f(), NOW)
    assert ok and reasons == []


def test_missing_date_is_not_treated_as_recent():
    ok, reasons = evaluate_job(_job(date_posted=None), _f(), NOW)
    assert not ok and any("unknown" in r for r in reasons)


def test_old_post_fails_24h():
    ok, reasons = evaluate_job(_job(date_posted=NOW - timedelta(hours=30)), _f(), NOW)
    assert not ok and any("24 hours" in r for r in reasons)


def test_non_us_and_unknown_are_distinguished():
    assert location_verdict("Bangalore, India") == "non_us"
    assert location_verdict("") == "unknown"
    ok, reasons = evaluate_job(_job(location="Bangalore, India", description="Java C2C"), _f(), NOW)
    assert not ok and any("Non-US" in r for r in reasons)


def test_bench_marketing_excluded():
    ok, reasons = evaluate_job(_job(description="Available consultant on bench. Java C2C, Dallas, TX"), _f(), NOW)
    assert not ok and any("bench" in r.lower() for r in reasons)


def test_all_reasons_reported_together():
    ok, reasons = evaluate_job(_job(employment_type="Full-Time", contract_type="", description="Permanent Java role Dallas TX",
                                    recruiter_email=""), _f(), NOW)
    assert not ok and len(reasons) >= 3


def test_settings_translation():
    f = filters_from_settings({"filter_usa_only": True, "filter_c2c_only": True, "filter_last_24h": True,
                               "filter_excluded_keywords": ["bench"], "filter_max_experience": 40})
    assert f.usa_only and f.c2c_only and f.posted_within_hours == 24 and f.exclude_keywords == ["bench"]
