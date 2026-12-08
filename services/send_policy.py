"""Pure send-policy helpers (no DB / network): CC/BCC cleaning, signature, send delay."""
from __future__ import annotations

import re
from datetime import datetime

_EMAIL = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def clean_addresses(raw: str, exclude: set[str] | None = None) -> list[str]:
    """Split on comma/semicolon/whitespace, keep syntactically valid unique addresses, drop excluded (e.g. the recipient)."""
    out, seen = [], {x.lower() for x in (exclude or set())}
    for part in re.split(r"[,;\s]+", raw or ""):
        part = part.strip()
        if part and _EMAIL.match(part) and part.lower() not in seen:
            seen.add(part.lower())
            out.append(part)
    return out


def invalid_addresses(raw: str) -> list[str]:
    return [p for p in re.split(r"[,;\s]+", raw or "") if p.strip() and not _EMAIL.match(p.strip())]


def apply_signature(body: str, signature: str) -> str:
    sig = (signature or "").strip()
    if not sig or sig in (body or ""):
        return body
    return f"{(body or '').rstrip()}\n\n{sig}\n"


def send_delay_remaining(last_sent_at: datetime | None, now: datetime, delay_seconds: int) -> int:
    """Seconds still to wait before the next live send (0 = go)."""
    if not last_sent_at or delay_seconds <= 0:
        return 0
    wait = delay_seconds - (now - last_sent_at).total_seconds()
    return max(0, int(wait + 0.999))
