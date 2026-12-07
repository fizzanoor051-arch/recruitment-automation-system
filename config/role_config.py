"""Role definitions: keywords and core skills per supported job role."""
from __future__ import annotations

ROLE_DEFINITIONS: dict[str, dict] = {
    "Java Developer": {"title_keywords": ["java developer", "java engineer", "java"], "core_skills": ["java", "spring", "spring boot", "hibernate", "maven", "microservices", "sql", "rest"]},
    "Python Developer": {"title_keywords": ["python developer", "python engineer", "python"], "core_skills": ["python", "django", "flask", "fastapi", "sql", "pandas", "rest", "aws"]},
    "React Developer": {"title_keywords": ["react developer", "react engineer", "frontend", "front end", "react"], "core_skills": ["react", "javascript", "typescript", "redux", "next.js", "html", "css"]},
    "Full Stack Developer": {"title_keywords": ["full stack", "fullstack", "full-stack"], "core_skills": ["react", "node.js", "javascript", "typescript", "sql", "mongodb", "rest", "docker"]},
    "Data Scientist": {"title_keywords": ["data scientist", "machine learning", "ml engineer"], "core_skills": ["python", "machine learning", "pandas", "scikit-learn", "tensorflow", "sql", "statistics"]},
    "Data Analyst": {"title_keywords": ["data analyst", "bi analyst", "analytics"], "core_skills": ["sql", "excel", "tableau", "power bi", "python", "statistics"]},
    "Business Analyst": {"title_keywords": ["business analyst", "systems analyst"], "core_skills": ["requirements gathering", "sql", "jira", "agile", "uml", "stakeholder management"]},
    "Software Engineer": {"title_keywords": ["software engineer", "software developer", "sde"], "core_skills": ["python", "java", "algorithms", "data structures", "sql", "git", "rest"]},
    "Cloud Engineer": {"title_keywords": ["cloud engineer", "cloud architect", "aws engineer", "azure engineer"], "core_skills": ["aws", "azure", "gcp", "terraform", "kubernetes", "docker", "linux"]},
    "DevOps Engineer": {"title_keywords": ["devops", "site reliability", "sre", "platform engineer"], "core_skills": ["ci/cd", "jenkins", "docker", "kubernetes", "terraform", "ansible", "aws", "linux"]},
}


def supported_roles() -> list[str]:
    return list(ROLE_DEFINITIONS)


def role_keywords(role: str) -> list[str]:
    return ROLE_DEFINITIONS.get(role, {}).get("title_keywords", [role.lower()])


def role_core_skills(role: str) -> list[str]:
    return ROLE_DEFINITIONS.get(role, {}).get("core_skills", [])


def role_for_title(title: str) -> str:
    """Map a job title to one of the supported roles ('Other' if none)."""
    t = (title or "").lower()
    for role in ROLE_DEFINITIONS:
        if role.lower() in t:
            return role
    for role, d in ROLE_DEFINITIONS.items():
        if any(k in t for k in d["title_keywords"] if len(k) > 4):
            return role
    return "Other"
