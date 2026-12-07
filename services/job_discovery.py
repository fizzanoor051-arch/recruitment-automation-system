"""Job discovery: manual entry, imports, authorized feeds, and public job-post URLs supplied by the user."""
from __future__ import annotations

import json
import re

import requests
from bs4 import BeautifulSoup

from backend.schemas import JobIn
from config.logging_config import get_logger
from integrations.job_source_adapters import assert_url_allowed
from services.text_utils import extract_emails
from services.skill_extractor import extract_skills

log = get_logger(__name__)
HEADERS = {"User-Agent": "RecruitmentAutomation/1.0 (+user-supplied URL fetch)"}


class JobFetchError(Exception):
    pass


def manual_job(**fields) -> JobIn:
    job = JobIn(**fields)
    if not job.required_skills:
        job.required_skills = extract_skills(f"{job.title} {job.description}")
    return job


def parse_job_html(html: str, url: str = "") -> JobIn:
    """Parse a public job page: prefers schema.org JobPosting JSON-LD, falls back to visible text."""
    soup = BeautifulSoup(html, "html.parser")
    data = None
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            payload = json.loads(tag.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        items = payload if isinstance(payload, list) else payload.get("@graph", [payload]) if isinstance(payload, dict) else []
        for it in items:
            if isinstance(it, dict) and it.get("@type") == "JobPosting":
                data = it
                break
        if data:
            break
    if data:
        desc_html = data.get("description", "") or ""
        desc = BeautifulSoup(desc_html, "html.parser").get_text("\n").strip()
        org = data.get("hiringOrganization") or {}
        loc = data.get("jobLocation") or {}
        if isinstance(loc, list) and loc:
            loc = loc[0]
        addr = (loc.get("address") or {}) if isinstance(loc, dict) else {}
        location = ", ".join(x for x in [addr.get("addressLocality"), addr.get("addressRegion"), addr.get("addressCountry") if isinstance(addr.get("addressCountry"), str) else ""] if x)
        et = data.get("employmentType", "")
        return JobIn(title=str(data.get("title", "")).strip() or "Untitled", company=str(org.get("name", "") if isinstance(org, dict) else org),
                     description=desc, location=location, employment_type=", ".join(et) if isinstance(et, list) else str(et),
                     required_skills=extract_skills(desc), url=url, source="url_import",
                     recruiter_email=(extract_emails(desc) or [""])[0])
    for t in soup(["script", "style", "nav", "footer"]):
        t.decompose()
    title = (soup.find("h1") or soup.find("title"))
    title_text = title.get_text(" ", strip=True) if title else "Untitled"
    text = re.sub(r"\n{3,}", "\n\n", soup.get_text("\n", strip=True))
    return JobIn(title=title_text[:300], description=text[:20000], required_skills=extract_skills(text),
                 url=url, source="url_import", recruiter_email=(extract_emails(text) or [""])[0])


def fetch_public_job_url(url: str, timeout: int = 20) -> JobIn:
    """Fetch ONE public job page that the user supplied. Pages requiring login are not supported."""
    assert_url_allowed(url)
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        resp.raise_for_status()
    except requests.RequestException as exc:
        log.error("URL fetch failed for %s: %s", url, exc)
        raise JobFetchError("Could not open that URL. It may require login or block automated access; paste the job text instead.") from exc
    return parse_job_html(resp.text, url)
