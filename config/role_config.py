
"""Role and search configuration for the Recruitment Automation System.

Contains the internship target keywords, role definitions, normalization helpers,
and reusable classification functions. This module performs no network access.
"""
from __future__ import annotations

import re
from typing import Any

ROLE_DEFINITIONS: dict[str, dict[str, list[str]]] = {
    "Java Developer": {
        "title_keywords": ["java developer", "java engineer", "java software engineer", "java"],
        "core_skills": ["java", "spring", "spring boot", "hibernate", "maven",
                        "microservices", "sql", "rest", "jpa", "junit"],
    },
    "Python Developer": {
        "title_keywords": ["python developer", "python engineer", "python"],
        "core_skills": ["python", "django", "flask", "fastapi", "sql", "pandas", "rest", "aws"],
    },
    "React Developer": {
        "title_keywords": ["react developer", "react engineer", "frontend", "front end", "react"],
        "core_skills": ["react", "javascript", "typescript", "redux", "next.js", "html", "css"],
    },
    "Full Stack Developer": {
        "title_keywords": ["full stack", "fullstack", "full-stack"],
        "core_skills": ["react", "node.js", "javascript", "typescript", "sql", "mongodb", "rest", "docker"],
    },
    "Data Scientist": {
        "title_keywords": ["data scientist", "machine learning", "ml engineer"],
        "core_skills": ["python", "machine learning", "pandas", "scikit-learn", "tensorflow", "sql"],
    },
    "Data Analyst": {
        "title_keywords": ["data analyst", "bi analyst", "analytics"],
        "core_skills": ["sql", "excel", "tableau", "power bi", "python", "statistics"],
    },
    "Business Analyst": {
        "title_keywords": ["business analyst", "systems analyst"],
        "core_skills": ["requirements gathering", "sql", "jira", "agile", "uml"],
    },
    "Software Engineer": {
        "title_keywords": ["software engineer", "software developer", "sde"],
        "core_skills": ["python", "java", "algorithms", "data structures", "sql", "git", "rest"],
    },
    "Cloud Engineer": {
        "title_keywords": ["cloud engineer", "cloud architect", "aws engineer", "azure engineer"],
        "core_skills": ["aws", "azure", "gcp", "terraform", "kubernetes", "docker", "linux"],
    },
    "DevOps Engineer": {
        "title_keywords": ["devops", "site reliability", "sre", "platform engineer"],
        "core_skills": ["ci/cd", "jenkins", "docker", "kubernetes", "terraform", "ansible", "aws"],
    },
}

# Exact internship search vocabulary. Search sources must be authorized.
INTERNSHIP_KEYWORDS: tuple[str, ...] = (
    "Java Developer C2C",
    "Bench",
    "Sales",
    "W2",
    "Full-Time",
    "Hotlist",
)

# Broader variants improve recall when querying permitted APIs/feeds.
KEYWORD_VARIANTS: dict[str, tuple[str, ...]] = {
    "Java Developer C2C": (
        "Java Developer C2C", "Java Engineer C2C", "Java Developer Corp to Corp",
        "Java Contract Developer",
    ),
    "Bench": ("Java Developer on Bench", "Bench Consultant", "Available on Bench"),
    "Sales": ("IT Staffing Sales", "Bench Sales Recruiter", "US IT Recruiter Sales"),
    "W2": ("Java Developer W2", "Java Engineer W2", "W2 Contract Java"),
    "Full-Time": ("Java Developer Full Time", "Java Engineer Full-Time"),
    "Hotlist": ("Java Developer Hotlist", "Consultant Hotlist", "Java Hotlist"),
}

US_STATE_CODES: frozenset[str] = frozenset({
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
    "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
    "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
    "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
    "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
    "DC",
})

US_LOCATION_TERMS: tuple[str, ...] = (
    "usa", "u.s.a", "united states", "united states of america",
    "remote usa", "remote - us", "remote, us", "within the us",
)

EMPLOYMENT_TYPE_TERMS: dict[str, tuple[str, ...]] = {
    "C2C": ("c2c", "corp to corp", "corp-to-corp", "corporation to corporation"),
    "W2": ("w2", "w-2", "w 2"),
    "1099": ("1099", "independent contractor"),
    "CONTRACT": ("contract", "contractor", "contract position", "contract role"),
    "FULL_TIME": ("full time", "full-time", "permanent", "direct hire"),
    "PART_TIME": ("part time", "part-time"),
}

DEFAULT_EXCLUDE_KEYWORDS: tuple[str, ...] = (
    "unpaid internship",
    "commission only",
    "no longer accepting applications",
    "position filled",
    "job closed",
)

# Email addresses that are generally automated inboxes, not recruiter contacts.
NON_PERSONAL_EMAIL_PREFIXES: tuple[str, ...] = (
    "noreply", "no-reply", "donotreply", "do-not-reply",
    "support", "privacy", "abuse", "postmaster",
)


def normalize_text(value: Any) -> str:
    """Normalize whitespace and case for reliable keyword comparisons."""
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def supported_roles() -> list[str]:
    return list(ROLE_DEFINITIONS.keys())


def role_keywords(role: str) -> list[str]:
    definition = ROLE_DEFINITIONS.get(role)
    return list(definition["title_keywords"]) if definition else [normalize_text(role)]


def role_core_skills(role: str) -> list[str]:
    definition = ROLE_DEFINITIONS.get(role)
    return list(definition["core_skills"]) if definition else []


def internship_search_keywords() -> list[str]:
    """Return the exact keyword set specified by the internship task."""
    return list(INTERNSHIP_KEYWORDS)


def expanded_keyword_variants(keywords: list[str] | tuple[str, ...] | None = None) -> list[str]:
    """Expand internship terms into useful API/feed search phrases without duplicates."""
    selected = list(keywords or INTERNSHIP_KEYWORDS)
    result: list[str] = []
    seen: set[str] = set()
    for keyword in selected:
        variants = KEYWORD_VARIANTS.get(keyword, (keyword,))
        for item in variants:
            key = normalize_text(item)
            if key and key not in seen:
                seen.add(key)
                result.append(item)
    return result


def role_for_title(title: str) -> str:
    """Map a job title to a supported role; return Other if unmatched."""
    text = normalize_text(title)
    for role, definition in ROLE_DEFINITIONS.items():
        if normalize_text(role) in text:
            return role
    for role, definition in ROLE_DEFINITIONS.items():
        for keyword in definition["title_keywords"]:
            if len(keyword) > 3 and normalize_text(keyword) in text:
                return role
    return "Other"


def classify_employment_type(text: str) -> list[str]:
    """Return all employment/contract labels explicitly detected in supplied text."""
    value = normalize_text(text)
    found: list[str] = []
    for label, terms in EMPLOYMENT_TYPE_TERMS.items():
        if any(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", value) for term in terms):
            found.append(label)
    return found


def is_us_location(location: str, description: str = "") -> bool:
    """Conservative US location check; does not infer country from a city name alone."""
    value = normalize_text(f"{location} {description}")
    if any(term in value for term in US_LOCATION_TERMS):
        return True

    # State abbreviations are accepted only when written as a location-like token.
    loc = normalize_text(location)
    if re.search(r",\s*[a-z]{2}\b", loc):
        suffix = re.search(r",\s*([a-z]{2})\b", loc)
        if suffix and suffix.group(1).upper() in US_STATE_CODES:
            return True

    # Common explicit country suffixes.
    if re.search(r"\b(united states|usa|us)\s*$", loc):
        return True
    return False
