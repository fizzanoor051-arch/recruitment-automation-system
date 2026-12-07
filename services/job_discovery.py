
"""Job discovery and structured parsing for permitted public job sources.

Supported:
- User-supplied public job URLs
- Schema.org JobPosting JSON-LD
- HTML metadata and visible text fallback
- Explicit recruiter email extraction (never guessed)
- Posting date and US location extraction

This module does not log into LinkedIn, scrape authenticated pages, bypass CAPTCHA,
or access private recruiter data.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from backend.schemas import JobIn
from config.logging_config import get_logger
from config.role_config import NON_PERSONAL_EMAIL_PREFIXES, normalize_text
from integrations.job_source_adapters import assert_url_allowed
from services.job_importer import _parse_date
from services.skill_extractor import extract_skills
from services.text_utils import extract_emails

log = get_logger(__name__)

HEADERS = {
    "User-Agent": "RecruitmentAutomation/2.0 (public job page parser; user-initiated request)",
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
}
MAX_RESPONSE_BYTES = 3_000_000
MAX_DESCRIPTION_CHARS = 30_000
REQUEST_TIMEOUT_SECONDS = 20


class JobFetchError(Exception):
    """Raised when a supplied public job page cannot be safely retrieved or parsed."""


def _clean(value: Any, limit: int = 1000) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()[:limit]


def _as_list(value: Any) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _is_job_posting(item: Any) -> bool:
    if not isinstance(item, dict):
        return False
    kind = item.get("@type", "")
    kinds = kind if isinstance(kind, list) else [kind]
    return any(str(x).lower() == "jobposting" for x in kinds)


def _walk_jsonld(payload: Any):
    """Yield dictionaries recursively from common JSON-LD structures."""
    if isinstance(payload, dict):
        yield payload
        graph = payload.get("@graph")
        if isinstance(graph, list):
            for child in graph:
                yield from _walk_jsonld(child)
        for key in ("mainEntity", "itemListElement", "about"):
            child = payload.get(key)
            if isinstance(child, (dict, list)):
                yield from _walk_jsonld(child)
    elif isinstance(payload, list):
        for child in payload:
            yield from _walk_jsonld(child)


def _extract_jsonld_job(soup: BeautifulSoup) -> dict | None:
    for tag in soup.find_all("script", attrs={"type": re.compile("application/ld\\+json", re.I)}):
        raw = tag.string or tag.get_text()
        if not raw.strip():
            continue
        try:
            payload = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            continue
        for item in _walk_jsonld(payload):
            if _is_job_posting(item):
                return item
    return None


def _html_to_text(value: Any) -> str:
    if not value:
        return ""
    soup = BeautifulSoup(str(value), "html.parser")
    return re.sub(r"\n{3,}", "\n\n", soup.get_text("\n", strip=True)).strip()


def _extract_location(job_data: dict) -> str:
    """Read structured jobLocation, including multiple locations."""
    locations = _as_list(job_data.get("jobLocation"))
    values: list[str] = []

    for loc in locations:
        if not isinstance(loc, dict):
            continue
        address = loc.get("address") or {}
        if isinstance(address, str):
            text = address.strip()
        elif isinstance(address, dict):
            parts = [
                _clean(address.get("streetAddress")),
                _clean(address.get("addressLocality")),
                _clean(address.get("addressRegion")),
                _clean(address.get("postalCode")),
                _clean(address.get("addressCountry")),
            ]
            text = ", ".join(x for x in parts if x)
        else:
            text = ""

        if text and text not in values:
            values.append(text)

    # Some publishers use applicantLocationRequirements for remote roles.
    for requirement in _as_list(job_data.get("applicantLocationRequirements")):
        if isinstance(requirement, dict):
            name = _clean(requirement.get("name"))
            if name and name not in values:
                values.append(name)

    if job_data.get("jobLocationType") == "TELECOMMUTE" and not values:
        values.append("Remote (country not specified)")

    return " | ".join(values)[:500]


def _extract_company(job_data: dict) -> str:
    organization = job_data.get("hiringOrganization") or {}
    if isinstance(organization, dict):
        return _clean(organization.get("name"), 200)
    return _clean(organization, 200)


def _extract_contact_email(text: str) -> str:
    """Return an explicitly published, non-automated email address, if present."""
    try:
        candidates = extract_emails(text or "")
    except Exception:  # Defensive: malformed page text must not crash the import.
        candidates = []

    for candidate in candidates:
        email = str(candidate).strip().lower()
        if not email or "@" not in email:
            continue
        local = email.split("@", 1)[0]
        if any(local.startswith(prefix) for prefix in NON_PERSONAL_EMAIL_PREFIXES):
            continue
        if email.endswith((".png", ".jpg", ".jpeg", ".webp", ".svg")):
            continue
        return email
    return ""


def _extract_recruiter_name(text: str) -> str:
    """Extract a name only when the page explicitly labels it as a contact."""
    patterns = (
        r"(?im)^\s*(?:recruiter|contact|hiring manager|talent acquisition)\s*:\s*"
        r"([A-Z][A-Za-z.' -]{2,80})\s*$",
        r"(?im)^\s*contact person\s*:\s*([A-Z][A-Za-z.' -]{2,80})\s*$",
    )
    for pattern in patterns:
        match = re.search(pattern, text or "")
        if match:
            name = re.sub(r"\s+", " ", match.group(1)).strip(" .,-")
            if len(name.split()) >= 2:
                return name[:200]
    return ""


def _extract_meta(soup: BeautifulSoup, *names: str) -> str:
    for name in names:
        tag = soup.find("meta", attrs={"property": name}) or soup.find(
            "meta", attrs={"name": name}
        )
        if tag and tag.get("content"):
            return _clean(tag["content"], 1000)
    return ""


def _job_from_structured_data(data: dict, url: str, page_text: str) -> JobIn:
    description = _html_to_text(data.get("description", ""))[:MAX_DESCRIPTION_CHARS]
    title = _clean(data.get("title"), 300) or "Untitled job"
    company = _extract_company(data)
    location = _extract_location(data)

    employment = data.get("employmentType", "")
    if isinstance(employment, list):
        employment_type = ", ".join(_clean(x, 100) for x in employment if x)
    else:
        employment_type = _clean(employment, 100)

    date_posted = _parse_date(data.get("datePosted"))
    full_text = "\n".join(x for x in (description, page_text) if x)
    email = _extract_contact_email(full_text)

    skills = extract_skills(f"{title}\n{description}")
    recruiter_name = _extract_recruiter_name(full_text)

    return JobIn(
        title=title,
        company=company,
        recruiter_name=recruiter_name,
        recruiter_email=email,
        description=description,
        location=location,
        employment_type=employment_type,
        contract_type="",
        required_skills=skills,
        experience_required=_clean(data.get("experienceRequirements"), 200),
        url=url,
        source="public_job_url",
        date_posted=date_posted,
    )


def parse_job_html(html: str, url: str = "") -> JobIn:
    """Parse one HTML page, preferring structured Schema.org JobPosting data."""
    if not isinstance(html, str) or not html.strip():
        raise JobFetchError("The supplied page is empty.")

    soup = BeautifulSoup(html, "html.parser")
    page_text = re.sub(
        r"\n{3,}",
        "\n\n",
        soup.get_text("\n", strip=True),
    )[:MAX_DESCRIPTION_CHARS]

    structured = _extract_jsonld_job(soup)
    if structured:
        return _job_from_structured_data(structured, url, page_text)

    # Fallback for job pages that do not publish Schema.org JSON-LD.
    for element in soup(["script", "style", "nav", "footer", "noscript", "svg"]):
        element.decompose()

    title_element = soup.find("h1") or soup.find("title")
    title = _clean(title_element.get_text(" ", strip=True) if title_element else "", 300)
    title = title or _extract_meta(soup, "og:title", "twitter:title") or "Untitled job"

    description = (
        _extract_meta(soup, "og:description", "description", "twitter:description")
        or page_text
    )[:MAX_DESCRIPTION_CHARS]

    company = (
        _extract_meta(soup, "og:site_name", "application-name")
        or ""
    )

    # Read explicit date metadata only; do not guess from page crawl time.
    posted_raw = (
        _extract_meta(soup, "article:published_time", "datePublished", "date")
        or ""
    )
    date_posted = _parse_date(posted_raw)

    combined = f"{title}\n{description}\n{page_text}"
    recruiter_email = _extract_contact_email(combined)
    recruiter_name = _extract_recruiter_name(combined)

    return JobIn(
        title=title,
        company=company,
        recruiter_name=recruiter_name,
        recruiter_email=recruiter_email,
        description=description,
        location="",
        employment_type="",
        contract_type="",
        required_skills=extract_skills(combined),
        experience_required="",
        url=url,
        source="public_job_url",
        date_posted=date_posted,
    )


def manual_job(**fields) -> JobIn:
    """Validate a manually entered job and infer skills from its actual text."""
    job = JobIn(**fields)
    if not job.required_skills:
        job.required_skills = extract_skills(f"{job.title} {job.description}")
    return job


def _validate_public_url(url: str) -> None:
    if not isinstance(url, str) or not url.strip():
        raise ValueError("Please provide a job post URL.")
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Only valid http:// or https:// URLs are supported.")
    assert_url_allowed(url.strip())


def fetch_public_job_url(
    url: str,
    timeout: int = REQUEST_TIMEOUT_SECONDS,
) -> JobIn:
    """Fetch a single public page supplied by the user; authenticated pages are unsupported."""
    clean_url = url.strip()
    _validate_public_url(clean_url)

    try:
        response = requests.get(
            clean_url,
            headers=HEADERS,
            timeout=(5, timeout),
            allow_redirects=True,
            stream=True,
        )
        response.raise_for_status()

        final_url = response.url
        _validate_public_url(final_url)

        content_type = response.headers.get("Content-Type", "").lower()
        if content_type and not any(
            kind in content_type for kind in ("text/html", "application/xhtml+xml")
        ):
            raise JobFetchError("The supplied URL did not return an HTML job page.")

        chunks: list[bytes] = []
        total = 0
        for chunk in response.iter_content(chunk_size=65536):
            if not chunk:
                continue
            total += len(chunk)
            if total > MAX_RESPONSE_BYTES:
                raise JobFetchError("The job page is too large to process safely.")
            chunks.append(chunk)

        encoding = response.encoding or "utf-8"
        html = b"".join(chunks).decode(encoding, errors="replace")

    except JobFetchError:
        raise
    except requests.RequestException as exc:
        log.warning("Public job URL fetch failed: %s", exc)
        raise JobFetchError(
            "Could not retrieve this public job page. It may require authentication, "
            "block automated requests, or be temporarily unavailable. You can import "
            "the job through CSV/JSON or paste its text manually."
        ) from exc
    finally:
        if "response" in locals():
            response.close()

    job = parse_job_html(html, final_url)
    if job.title == "Untitled job" and not job.description:
        raise JobFetchError("The page did not contain recognizable job information.")
    return job


def parse_job_text(text: str, *, source: str = "manual_text", url: str = "") -> JobIn:
    """Convert pasted job-post text into a validated JobIn record."""
    content = re.sub(r"\r\n?", "\n", (text or "")).strip()
    if not content:
        raise ValueError("Paste the job post text first.")

    lines = [line.strip() for line in content.splitlines() if line.strip()]
    title = lines[0][:300] if lines else "Untitled job"

    email = _extract_contact_email(content)
    recruiter = _extract_recruiter_name(content)

    location = ""
    for line in lines:
        if re.search(r"(?i)\b(remote|united states|USA|U\.S\.|,\s*[A-Z]{2}\b)", line):
            if len(line) <= 200:
                location = line
                break

    return JobIn(
        title=title,
        recruiter_name=recruiter,
        recruiter_email=email,
        description=content[:MAX_DESCRIPTION_CHARS],
        location=location,
        required_skills=extract_skills(content),
        url=url,
        source=source,
    )
