"""Persistent, validated application settings (survive restarts).

Stored as JSON in data/app_settings.json. Environment variables keep precedence for secrets: this module never
stores or exports API keys, tokens or passwords.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from config.logging_config import get_logger
from config.settings import BASE_DIR

log = get_logger(__name__)

SETTINGS_FILE = BASE_DIR / "data" / "app_settings.json"

DEFAULTS: dict[str, Any] = {
    # email safety
    "email_test_mode": True,
    "email_test_address": "",
    "daily_send_limit": 25,
    "send_delay_seconds": 30,
    "default_cc": "",
    "default_bcc": "",
    "email_signature": "",
    "followup_wait_days": 7,
    "followup_max_count": 1,
    # job filters
    "filter_usa_only": True,
    "filter_c2c_only": True,
    "filter_contract_only": True,
    "filter_last_24h": False,
    "filter_require_recruiter_email": False,
    "filter_min_experience": 0,
    "filter_max_experience": 40,
    "filter_excluded_keywords": ["bench", "available consultant", "h1b transfer", "opt/cpt", "w2 only"],
    "filter_required_skills": [],
    "filter_target_roles": [],
    # candidate defaults
    "default_candidate_id": "",
    "default_location": "",
    # AI
    "preferred_ai_provider": "gemini",
    "preferred_ai_model": "",
    "ai_temperature": 0.2,
    "ai_max_tokens": 2048,
    # security / uploads
    "max_upload_mb": 10,
    "allowed_document_types": ["pdf", "docx"],
    "audit_log_enabled": True,
}

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SENSITIVE_HINTS = ("key", "password", "secret", "token", "credential")


class SettingsValidationError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def _as_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"[,\n]", value)
    return [str(v).strip() for v in (value or []) if str(v).strip()]


def validate(values: dict[str, Any]) -> dict[str, Any]:
    """Return a cleaned copy of `values` (merged over defaults) or raise SettingsValidationError."""
    out = {**DEFAULTS, **{k: v for k, v in values.items() if k in DEFAULTS}}
    errors: list[str] = []

    for key in ("email_test_mode", "filter_usa_only", "filter_c2c_only", "filter_contract_only", "filter_last_24h",
                "filter_require_recruiter_email", "audit_log_enabled"):
        out[key] = bool(out[key])

    for key, lo, hi in (("daily_send_limit", 0, 500), ("send_delay_seconds", 0, 3600), ("followup_wait_days", 1, 90),
                        ("followup_max_count", 0, 5), ("max_upload_mb", 1, 50), ("ai_max_tokens", 64, 32000),
                        ("filter_min_experience", 0, 60), ("filter_max_experience", 0, 60)):
        try:
            out[key] = int(out[key])
        except (TypeError, ValueError):
            errors.append(f"{key} must be a whole number")
            continue
        if not lo <= out[key] <= hi:
            errors.append(f"{key} must be between {lo} and {hi}")
    if not errors and out["filter_min_experience"] > out["filter_max_experience"]:
        errors.append("Minimum experience cannot exceed maximum experience")

    try:
        out["ai_temperature"] = float(out["ai_temperature"])
        if not 0.0 <= out["ai_temperature"] <= 2.0:
            errors.append("ai_temperature must be between 0 and 2")
    except (TypeError, ValueError):
        errors.append("ai_temperature must be a number")

    out["email_test_address"] = str(out["email_test_address"]).strip()
    if out["email_test_address"] and not _EMAIL_RE.match(out["email_test_address"]):
        errors.append("Test recipient is not a valid email address")
    if not out["email_test_mode"] and not out["email_test_address"]:
        pass  # live mode does not need a test address
    if out["email_test_mode"] and not out["email_test_address"]:
        log.info("Test mode is on but no test recipient is configured; sends will be blocked until one is set")

    for key in ("default_cc", "default_bcc"):
        addrs = _as_list(out[key])
        bad = [a for a in addrs if not _EMAIL_RE.match(a)]
        if bad:
            errors.append(f"{key} has invalid address(es): {', '.join(bad)}")
        out[key] = ", ".join(addrs)

    for key in ("filter_excluded_keywords", "filter_required_skills", "filter_target_roles"):
        out[key] = _as_list(out[key])
    out["allowed_document_types"] = [t.lower().lstrip(".") for t in _as_list(out["allowed_document_types"])
                                     if t.lower().lstrip(".") in ("pdf", "docx")] or ["pdf", "docx"]
    out["preferred_ai_provider"] = str(out["preferred_ai_provider"]).lower()
    if out["preferred_ai_provider"] not in ("gemini", "groq", "openrouter"):
        errors.append("Preferred AI provider must be gemini, groq or openrouter")
    out["email_signature"] = str(out["email_signature"])[:2000]

    if errors:
        raise SettingsValidationError(errors)
    return out


def load(path: Path | None = None) -> dict[str, Any]:
    """Load persisted settings merged over defaults. A corrupt file falls back to defaults (and is logged)."""
    path = path or SETTINGS_FILE
    if not path.is_file():
        return dict(DEFAULTS)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return validate(raw if isinstance(raw, dict) else {})
    except (OSError, json.JSONDecodeError, SettingsValidationError) as exc:
        log.warning("Could not read %s (%s); using defaults", path, exc)
        return dict(DEFAULTS)


def save(values: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    """Validate and atomically persist. Raises SettingsValidationError; never writes invalid data."""
    path = path or SETTINGS_FILE
    clean = validate(values)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(clean, fh, indent=2, sort_keys=True)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return clean


def reset(path: Path | None = None) -> dict[str, Any]:
    return save(dict(DEFAULTS), path)


def sanitized_export(values: dict[str, Any] | None = None, env_status: dict[str, bool] | None = None) -> dict[str, Any]:
    """Configuration safe to share: never contains secrets. Env secrets appear only as configured yes/no."""
    values = values if values is not None else load()
    safe = {k: v for k, v in values.items() if not any(h in k.lower() for h in SENSITIVE_HINTS)}
    return {"settings": safe, "secrets_configured": dict(env_status or {}),
            "note": "API keys, tokens and passwords are intentionally excluded."}


def run_checks(values: dict[str, Any], env_status: dict[str, bool] | None = None) -> list[tuple[str, str, str]]:
    """Non-destructive validation. Returns (check, level, message) where level is ok/warn/error."""
    results: list[tuple[str, str, str]] = []
    try:
        clean = validate(values)
        results.append(("Settings values", "ok", "All values are valid."))
    except SettingsValidationError as exc:
        return [("Settings values", "error", e) for e in exc.errors]
    if clean["email_test_mode"]:
        if clean["email_test_address"]:
            results.append(("Test mode", "ok", f"Test mode on; all mail routes to {clean['email_test_address']}."))
        else:
            results.append(("Test mode", "error", "Test mode is on but no test recipient is set; test sends will be blocked."))
    else:
        results.append(("Test mode", "warn", "LIVE mode: approved emails go to real recruiters."))
    env_status = env_status or {}
    if not env_status.get("SECRET_KEY"):
        results.append(("Credential encryption", "warn", "SECRET_KEY is not set; keys cannot be stored encrypted."))
    else:
        results.append(("Credential encryption", "ok", "SECRET_KEY is set."))
    provider_key = {"gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY", "openrouter": "OPENROUTER_API_KEY"}[clean["preferred_ai_provider"]]
    if env_status.get(provider_key):
        results.append(("AI provider", "ok", f"{clean['preferred_ai_provider']} key found in environment."))
    else:
        results.append(("AI provider", "warn", f"No {provider_key} in environment; AI features run in no-AI mode unless a key is saved in Integrations."))
    if clean["daily_send_limit"] == 0:
        results.append(("Daily limit", "warn", "Daily send limit is 0: nothing can be sent."))
    return results
