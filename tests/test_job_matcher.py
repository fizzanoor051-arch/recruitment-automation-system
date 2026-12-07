
from backend.schemas import JobIn
from services.job_importer import (
    JobFilters,
    apply_filters,
    import_csv_text,
    import_json_text,
)
from services.job_matcher import match_candidate_to_job
from services.skill_extractor import extract_skills


CAND = {
    "skills": ["React", "Next.js", "TypeScript", "Node.js", "MongoDB"],
    "primary_role": "React Developer",
    "years_experience": 6,
    "current_location": "Austin, TX",
    "preferred_locations": ["Texas", "Remote"],
    "employment_type": "C2C",
    "work_authorization": "H1B",
}

JOB = {
    "title": "Full Stack React Developer",
    "description": (
        "Build apps with React, Next.js, TypeScript, Node.js, "
        "MongoDB and GraphQL. 5+ years."
    ),
    "required_skills": [
        "React",
        "Next.js",
        "TypeScript",
        "Node.js",
        "MongoDB",
        "GraphQL",
    ],
    "location": "Remote",
    "contract_type": "C2C",
}


def test_match_is_transparent_and_strong():
    r = match_candidate_to_job(CAND, JOB)

    assert r.score >= 80, r
    assert r.recommendation == "Strong Match"
    assert "GraphQL" in r.missing_skills
    assert "GraphQL" not in r.matched_skills
    assert set(["React", "Next.js", "TypeScript"]) <= set(r.matched_skills)
    assert any("Missing skills" in x for x in r.reasons)


def test_missing_skill_never_credited():
    cand = dict(CAND, skills=["React"])
    r = match_candidate_to_job(cand, JOB)

    assert r.matched_skills == ["React"]
    assert len(r.missing_skills) == 5
    assert r.score < match_candidate_to_job(CAND, JOB).score


def test_weak_match_for_unrelated_job():
    job = {
        "title": "Senior Java Architect",
        "description": "Java, Spring Boot, Hibernate, Kafka. 12+ years",
        "location": "New York, NY",
    }

    r = match_candidate_to_job(dict(CAND, years_experience=2), job)

    assert r.score < 40
    assert r.recommendation == "Weak Match"


def test_citizen_only_blocks_work_auth():
    job = dict(
        JOB,
        description=JOB["description"] + " US citizens only.",
    )

    r = match_candidate_to_job(CAND, job)

    assert r.breakdown["work_authorization"] == 0.0


def test_extract_skills():
    s = extract_skills(
        "We need Python, Spring Boot and AWS; "
        "experience with C++ and Node.js"
    )

    assert {"Python", "Spring Boot", "AWS", "C++", "Node.js"} <= set(s)
    assert "Java" not in s


def test_csv_import_with_aliases_and_errors():
    csv_text = (
        "Job Title,Company Name,Recruiter Email,Location,Skills\n"
        'Python Developer,Acme,Jane@Acme.com,Austin TX,"Python, Django"\n'
        ",NoTitle,x@y.com,NYC,Java\n"
        "Java Dev,Foo,not-an-email,NYC,Java\n"
    )

    rep = import_csv_text(csv_text)

    assert rep.ok_count == 1
    assert len(rep.errors) == 2

    j = rep.jobs[0]

    assert j.recruiter_email == "jane@acme.com"
    assert j.required_skills == ["Python", "Django"]


def test_json_import_variants():
    rep = import_json_text(
        '{"jobs": [{"title": "Data Analyst", "company": "X", '
        '"description": "SQL and Tableau"}]}'
    )

    assert rep.ok_count == 1
    assert rep.jobs[0].required_skills == ["SQL", "Tableau"]

    assert import_json_text("{bad").errors


def test_filters():
    jobs = [
        JobIn(
            title="Python Developer",
            company="A",
            location="Dallas, TX",
            contract_type="C2C",
            description="Python Django 5 years",
        ),
        JobIn(
            title="Python Developer",
            company="B",
            location="London, UK",
            description="Python full time",
        ),
        JobIn(
            title="Java Developer",
            company="C",
            location="Remote, USA",
            contract_type="Contract",
            description="Java staffing agency",
        ),
    ]

    assert len(apply_filters(jobs, JobFilters(usa_only=True))) == 2

    assert [
        j.company
        for j in apply_filters(jobs, JobFilters(c2c_only=True))
    ] == ["A"]

    assert [
        j.company
        for j in apply_filters(
            jobs,
            JobFilters(exclude_keywords=["staffing"]),
        )
    ] == ["A", "B"]

    assert len(
        apply_filters(jobs, JobFilters(target_titles=["java"]))
    ) == 1
