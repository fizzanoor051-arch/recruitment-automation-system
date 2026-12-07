"""Safety-focused regression tests for generated and routed outreach."""
import pytest

from integrations.gmail_client import GmailError, resolve_recipient
from services.email_generator import check_email_claims

CANDIDATE = {
    "full_name": "Taylor Example",
    "email": "taylor@example.com",
    "skills": ["React", "TypeScript"],
    "years_experience": 2,
}


def test_unverified_skill_claim_is_flagged_before_outreach():
    assert check_email_claims("I have expert Kubernetes experience.", CANDIDATE) == [
        "Mentions unverified skill: Kubernetes"
    ]


def test_verified_skill_claim_is_allowed():
    assert check_email_claims("I have worked with React and TypeScript.", CANDIDATE) == []


def test_test_mode_routes_message_to_configured_test_inbox():
    assert resolve_recipient("recruiter@company.com", True, "qa@example.com") == "qa@example.com"


def test_test_mode_without_test_inbox_fails_closed():
    with pytest.raises(GmailError):
        resolve_recipient("recruiter@company.com", True, "")


def test_live_mode_uses_explicit_recruiter_address_only():
    assert resolve_recipient("recruiter@company.com", False, "qa@example.com") == "recruiter@company.com"
