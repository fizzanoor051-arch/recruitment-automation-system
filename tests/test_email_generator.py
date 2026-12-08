from services.email_generator import (
    check_email_claims,
    generate_followup_email,
    generate_initial_email,
)

CAND = {"full_name": "Jane Doe", "email": "jane@example.com", "phone": "+1 555 000 1111", "skills": ["Python", "AWS", "Django"],
        "years_experience": 6, "primary_role": "Python Developer"}
REC = {"name": "sam lee", "email": "sam@acme.com"}
JOB = {"title": "Python Developer", "company": "Globex", "description": "Python, AWS, Kubernetes and GraphQL needed",
       "required_skills": ["Python", "AWS", "Kubernetes"]}


def test_initial_email_uses_only_verified_skills():
    d = generate_initial_email(CAND, REC, JOB)
    assert d.subject == "Python Developer - Jane Doe (Globex)"
    assert d.verified_skills_used == ["Python", "AWS"]
    assert "Hi Sam," in d.body and "Python and AWS" in d.body and "Kubernetes" not in d.body
    assert "6 years" in d.body and "attached my resume" in d.body and "Jane Doe" in d.body


def test_followup_is_threaded_subject():
    f = generate_followup_email(CAND, REC, JOB, "Python Developer - Jane Doe (Globex)")
    assert f.subject.startswith("Re: Python Developer")
    assert generate_followup_email(CAND, REC, JOB, "Re: x").subject == "Re: x"
    assert "following up" in f.body


def test_no_overlap_does_not_invent():
    d = generate_initial_email(dict(CAND, skills=["COBOL"]), REC, JOB)
    assert d.verified_skills_used == [] and "Python" not in d.body.split("Best regards")[0].replace("Python Developer", "")


def test_edit_claim_check_flags_unverified_skill():
    assert check_email_claims("I have deep Kubernetes and Python experience", CAND) == ["Mentions unverified skill: Kubernetes"]
    assert check_email_claims("I know Python", CAND) == []


def test_ai_draft_is_used_only_when_verified_claims_pass():
    from integrations.ai_manager import AIResult

    class Manager:
        def __init__(self, body):
            self.body = body

        def generate_json(self, system, user):
            return AIResult(data={"subject": "Python role — Jane", "body": self.body},
                            provider="gemini", raw="{}")

    valid = generate_initial_email(
        CAND, REC, JOB, ai_manager=Manager("Hi Sam, I work with Python and AWS. Thank you, Jane."),
        attachment_available=False,
    )
    assert valid.ai_provider == "gemini" and "Python and AWS" in valid.body

    invalid = generate_initial_email(
        CAND, REC, JOB, ai_manager=Manager("Hi Sam, I have Kubernetes experience. Thanks, Jane."),
        attachment_available=False,
    )
    assert invalid.ai_provider == "template (AI fallback)"
    assert "Kubernetes" not in invalid.body
    assert "attached my resume" not in invalid.body.lower()
