"""Small dependency-free text helpers."""
from __future__ import annotations

import re

_EMAIL_FIND = re.compile(r"[A-Za-z0-9._%+\-']+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_NOREPLY = re.compile(r"^(no[-_.]?reply|donotreply|do[-_.]not[-_.]reply)@", re.IGNORECASE)


def extract_emails(text: str) -> list[str]:
    """Emails literally present in text (deduped, lowercased, no-reply excluded). Never guesses."""
    seen, out = set(), []
    for e in _EMAIL_FIND.findall(text or ""):
        e = e.lower().rstrip(".")
        if e not in seen and not _NOREPLY.match(e):
            seen.add(e)
            out.append(e)
    return out


def norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


NUM_RE = re.compile(r"\d[\d,]*\.?\d*\s*%?|\$\s?\d[\d,]*\.?\d*[kKmMbB]?")


def numbers_in(text: str) -> set[str]:
    return {re.sub(r"[\s,]", "", n).lower() for n in NUM_RE.findall(text or "")}
