"""Regression tests for the job-import filter pipeline."""
from services.job_importer import JobFilters, apply_filters, import_csv_text


def _jobs():
    report = import_csv_text(
        "title,company,location,employment_type,contract_type,required_skills,description\n"
        'Senior React Developer,Acme,New York NY USA,Contract,C2C,"React;TypeScript",Remote US role\n'
        'Python Engineer,Globex,Lahore Pakistan,Full-time,Perm,Python,On-site role\n'
        'Frontend Developer,Northstar,Remote US,Contract,W2,"React;JavaScript",Remote US role\n'
    )
    assert report.ok_count == 3, report.errors
    return report.jobs


def test_filter_combination_requires_all_requested_conditions():
    result = apply_filters(_jobs(), JobFilters(
        usa_only=True, contract_only=True, target_titles=["developer"],
        required_skills=["React"], exclude_keywords=["internship"],
    ))
    assert [job.company for job in result] == ["Acme", "Northstar"]


def test_c2c_filter_excludes_w2_contract():
    result = apply_filters(_jobs(), JobFilters(c2c_only=True))
    assert [job.company for job in result] == ["Acme"]


def test_any_skills_filter_accepts_one_matching_skill():
    result = apply_filters(_jobs(), JobFilters(any_skills=["TypeScript", "Python"]))
    assert {job.company for job in result} == {"Acme", "Globex"}
