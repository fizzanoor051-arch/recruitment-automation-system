"""Keyword/skill extraction from free text using a curated vocabulary (no AI, deterministic)."""
from __future__ import annotations

import re

SKILL_VOCAB: dict[str, list[str]] = {
    # canonical name -> aliases
    "Java": ["java"], "Spring Boot": ["spring boot", "springboot"], "Spring": ["spring"], "Hibernate": ["hibernate"],
    "Maven": ["maven"], "Microservices": ["microservices", "micro services"], "Python": ["python"],
    "Django": ["django"], "Flask": ["flask"], "FastAPI": ["fastapi"], "Pandas": ["pandas"], "NumPy": ["numpy"],
    "React": ["react", "react.js", "reactjs"], "Next.js": ["next.js", "nextjs"], "Redux": ["redux"],
    "TypeScript": ["typescript"], "JavaScript": ["javascript", "js", "es6"], "Node.js": ["node.js", "nodejs", "node"],
    "Angular": ["angular"], "Vue": ["vue", "vue.js"], "HTML": ["html", "html5"], "CSS": ["css", "css3"],
    "GraphQL": ["graphql"], "REST": ["rest", "restful", "rest api", "rest apis"], "SQL": ["sql"],
    "PostgreSQL": ["postgresql", "postgres"], "MySQL": ["mysql"], "MongoDB": ["mongodb", "mongo"],
    "Redis": ["redis"], "Kafka": ["kafka"], "AWS": ["aws", "amazon web services"], "Azure": ["azure"],
    "GCP": ["gcp", "google cloud"], "Docker": ["docker"], "Kubernetes": ["kubernetes", "k8s"],
    "Terraform": ["terraform"], "Ansible": ["ansible"], "Jenkins": ["jenkins"], "CI/CD": ["ci/cd", "cicd", "ci cd"],
    "Git": ["git", "github", "gitlab"], "Linux": ["linux"], "Machine Learning": ["machine learning", "ml"],
    "Deep Learning": ["deep learning"], "TensorFlow": ["tensorflow"], "PyTorch": ["pytorch"],
    "Scikit-learn": ["scikit-learn", "sklearn"], "Statistics": ["statistics", "statistical"],
    "Tableau": ["tableau"], "Power BI": ["power bi", "powerbi"], "Excel": ["excel"], "Spark": ["spark", "pyspark"],
    "Airflow": ["airflow"], "Snowflake": ["snowflake"], "JIRA": ["jira"], "Agile": ["agile", "scrum"],
    "UML": ["uml"], "Requirements Gathering": ["requirements gathering", "requirement gathering"],
    "Stakeholder Management": ["stakeholder management"], "C#": ["c#"], ".NET": [".net", "dotnet"],
    "C++": ["c++"], "Go": ["golang"], "Ruby": ["ruby"], "PHP": ["php"], "Swift": ["swift"], "Kotlin": ["kotlin"],
    "Selenium": ["selenium"], "JUnit": ["junit"], "Pytest": ["pytest"], "Jest": ["jest"],
    "Algorithms": ["algorithms"], "Data Structures": ["data structures"], "OAuth": ["oauth"],
}

_ALIAS_TO_CANON: dict[str, str] = {}
for canon, aliases in SKILL_VOCAB.items():
    for a in aliases + [canon.lower()]:
        _ALIAS_TO_CANON[a.lower()] = canon


def _alias_pattern(alias: str) -> re.Pattern:
    return re.compile(r"(?<![A-Za-z0-9+#.])" + re.escape(alias) + r"(?![A-Za-z0-9+#])", re.IGNORECASE)


_PATTERNS = {alias: _alias_pattern(alias) for alias in _ALIAS_TO_CANON}


def canonical(skill: str) -> str:
    """Normalise a user-typed skill to its canonical name (unknown skills are kept as typed, title-preserved)."""
    s = (skill or "").strip()
    return _ALIAS_TO_CANON.get(s.lower(), s)


def extract_skills(text: str) -> list[str]:
    """Return canonical skills found in text, in order of first appearance."""
    if not text:
        return []
    hits: dict[str, int] = {}
    for alias, pat in _PATTERNS.items():
        mo = pat.search(text)
        if mo:
            canon = _ALIAS_TO_CANON[alias]
            hits[canon] = min(hits.get(canon, 10**9), mo.start())
    # drop "Spring" if "Spring Boot" matched only because of overlap
    if "Spring Boot" in hits and "Spring" in hits and not re.search(r"(?<!boot )\bspring\b(?! boot)", text, re.IGNORECASE):
        hits.pop("Spring", None)
    return [k for k, _ in sorted(hits.items(), key=lambda kv: kv[1])]


def extract_experience_years(text: str) -> float | None:
    """Find minimum years requirement like '5+ years' or '3-5 years'."""
    if not text:
        return None
    m = re.search(r"(\d{1,2})\s*(?:\+|-\s*\d{1,2}|to\s*\d{1,2})?\s*(?:\+)?\s*(?:years|yrs)", text, re.IGNORECASE)
    return float(m.group(1)) if m else None
