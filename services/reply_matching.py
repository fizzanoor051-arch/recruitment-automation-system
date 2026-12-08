"""Pure helpers to classify inbound messages and match them to outreach records."""
from __future__ import annotations

import re

_BOUNCE_FROM = re.compile(r"mailer-daemon|postmaster|mail delivery subsystem", re.IGNORECASE)
_BOUNCE_SUBJ = re.compile(r"delivery status notification|undeliverable|delivery failure|failure notice|returned mail|mail delivery failed", re.IGNORECASE)
_AUTO_SUBJ = re.compile(r"^(automatic reply|auto[- ]?reply|out of office|autoreply)", re.IGNORECASE)
_UNSUB = re.compile(r"\b(unsubscribe|remove me|stop (emailing|contacting|sending)|do not contact|don'?t contact|take me off)\b", re.IGNORECASE)
_ADDR = re.compile(r"[\w.+'\-]+@[\w.\-]+\.[A-Za-z]{2,}")


def extract_address(header_value: str) -> str:
    m = _ADDR.search(header_value or "")
    return m.group(0).lower() if m else ""


def normalize_subject(subject: str) -> str:
    s = (subject or "").strip()
    while True:
        n = re.sub(r"^(re|fw|fwd)\s*:\s*", "", s, flags=re.IGNORECASE)
        if n == s:
            break
        s = n
    return re.sub(r"\s+", " ", s).lower()


def classify_inbound(headers: dict, own_addresses: set[str]) -> str:
    """Returns 'own' | 'bounce' | 'auto_reply' | 'reply'."""
    h = {k.lower(): v for k, v in headers.items()}
    sender = h.get("from", "")
    if extract_address(sender) in {a.lower() for a in own_addresses}:
        return "own"
    if _BOUNCE_FROM.search(sender) or _BOUNCE_SUBJ.search(h.get("subject", "")):
        return "bounce"
    auto = h.get("auto-submitted", "no").strip().lower()
    if (auto and auto != "no") or _AUTO_SUBJ.search(h.get("subject", "")):
        return "auto_reply"
    return "reply"


def detect_unsubscribe(text: str) -> bool:
    return bool(_UNSUB.search(text or ""))


def _ids(value: str) -> set[str]:
    return set(re.findall(r"<[^>]+>", value or ""))


def match_inbound(inbound: dict, index: list[dict]) -> str | None:
    """inbound: {thread_id, headers{from,subject,in-reply-to,references}}.
    index: [{id, thread_id, rfc_ids:set[str], recruiter_email, subject}]. Returns outreach id or None.
    Priority: Gmail thread > In-Reply-To/References > (sender == recruiter AND same normalized subject)."""
    h = {k.lower(): v for k, v in inbound.get("headers", {}).items()}
    tid = inbound.get("thread_id")
    if tid:
        for o in index:
            if o.get("thread_id") and o["thread_id"] == tid:
                return o["id"]
    refs = _ids(h.get("in-reply-to", "")) | _ids(h.get("references", ""))
    if refs:
        for o in index:
            if refs & set(o.get("rfc_ids", ())):
                return o["id"]
    sender = extract_address(h.get("from", ""))
    subj = normalize_subject(h.get("subject", ""))
    if sender:
        for o in index:
            if o.get("recruiter_email", "").lower() == sender and subj and subj == normalize_subject(o.get("subject", "")):
                return o["id"]
    return None
