"""Tests that extraction uses only contact data explicitly present in source text."""
from services.text_utils import extract_emails


def test_extracts_literal_emails_deduplicates_and_normalizes():
    source = "Contact Jane at JANE@Example.com; backup jane@example.com or hr@acme.org."
    assert extract_emails(source) == ["jane@example.com", "hr@acme.org"]


def test_does_not_guess_emails_from_names_or_domains():
    source = "Jane Doe works at acme.com. No email address was provided."
    assert extract_emails(source) == []


def test_excludes_no_reply_addresses():
    assert extract_emails("noreply@acme.com and recruiter@acme.com") == ["recruiter@acme.com"]
