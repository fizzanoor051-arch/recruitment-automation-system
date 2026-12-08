from datetime import datetime, timedelta

from integrations.gmail_client import build_mime
from services.send_policy import (
    apply_signature,
    clean_addresses,
    invalid_addresses,
    send_delay_remaining,
)

NOW = datetime(2026, 12, 7, 12, 0, 0)


def test_clean_addresses_dedupes_and_excludes_recipient():
    assert clean_addresses("a@x.com; b@x.com, A@x.com bad r@y.com", {"r@y.com"}) == ["a@x.com", "b@x.com"]
    assert invalid_addresses("a@x.com, bad") == ["bad"]


def test_signature_not_duplicated():
    once = apply_signature("Hello", "Regards,\nFaiza")
    assert once.endswith("Faiza\n") and apply_signature(once, "Regards,\nFaiza") == once
    assert apply_signature("Hello", "") == "Hello"


def test_send_delay():
    assert send_delay_remaining(None, NOW, 30) == 0
    assert send_delay_remaining(NOW - timedelta(seconds=10), NOW, 30) == 20
    assert send_delay_remaining(NOW - timedelta(seconds=40), NOW, 30) == 0
    assert send_delay_remaining(NOW, NOW, 0) == 0


def test_build_mime_sets_cc_bcc_and_threading_headers():
    msg = build_mime("to@x.com", "Re: Hi", "body", "me@x.com", cc=["c@x.com"], bcc=["b@x.com"],
                     in_reply_to="<orig@x>", references="<orig@x>")
    assert msg["Cc"] == "c@x.com" and msg["Bcc"] == "b@x.com"
    assert msg["In-Reply-To"] == "<orig@x>" and msg["References"] == "<orig@x>"
    plain = build_mime("to@x.com", "S", "b", "me@x.com")
    assert plain["Cc"] is None and plain["Bcc"] is None
