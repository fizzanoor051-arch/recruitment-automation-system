"""Structured logging with automatic secret redaction."""
from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler

from config.settings import get_settings

_SECRET_PATTERNS = [
    re.compile(r"(AIza[0-9A-Za-z_\-]{20,})"),                 # Google API keys
    re.compile(r"(gsk_[0-9A-Za-z]{20,})"),                    # Groq
    re.compile(r"(sk-or-[0-9A-Za-z_\-]{20,})"),               # OpenRouter
    re.compile(r"(ya29\.[0-9A-Za-z_\-]{20,})"),               # Google OAuth access tokens
    re.compile(r"(?i)(api[_-]?key|token|password|secret)(\s*[=:]\s*)([^\s,;'\"]+)"),
]


def redact(text: str) -> str:
    out = str(text)
    for pat in _SECRET_PATTERNS[:-1]:
        out = pat.sub("***REDACTED***", out)
    out = _SECRET_PATTERNS[-1].sub(lambda m: f"{m.group(1)}{m.group(2)}***REDACTED***", out)
    return out


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = ()
        return True


_configured = False


def setup_logging() -> None:
    global _configured
    if _configured:
        return
    s = get_settings()
    fmt = logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
    root = logging.getLogger()
    root.setLevel(getattr(logging, s.log_level.upper(), logging.INFO))
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    sh.addFilter(RedactingFilter())
    root.addHandler(sh)
    try:
        fh = RotatingFileHandler(s.logs_dir / "app.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        fh.addFilter(RedactingFilter())
        root.addHandler(fh)
    except OSError:
        pass
    _configured = True


def get_logger(name: str) -> logging.Logger:
    setup_logging()
    return logging.getLogger(name)
