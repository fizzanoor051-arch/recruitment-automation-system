
"""Encrypted API-key storage in the database.

Plaintext API keys are never persisted or logged.
Only a short, non-sensitive hint is stored for display.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import models as m
from backend import repositories as repo
from services import secure_store


PROVIDERS = ("gemini", "groq", "openrouter")


def mask(secret: str) -> str:
    """Return a safe hint without exposing the token suffix."""
    if not secret:
        return "***"

    if len(secret) <= 10:
        return "***"

    # Never expose the last characters of an API key.
    return f"{secret[:4]}..."


def save_api_key(session: Session, provider: str, api_key: str) -> None:
    """Encrypt and save an API key for a supported provider."""
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider")

    api_key = api_key.strip()

    if not api_key or any(char.isspace() for char in api_key):
        raise ValueError("API key looks invalid")

    token = secure_store.encrypt(api_key)

    row = session.scalar(
        select(m.IntegrationCredential).where(
            m.IntegrationCredential.provider == provider,
            m.IntegrationCredential.name == "api_key",
        )
    )

    safe_hint = mask(api_key)

    if row:
        row.encrypted_value = token
        row.meta = {"hint": safe_hint}
    else:
        session.add(
            m.IntegrationCredential(
                provider=provider,
                name="api_key",
                encrypted_value=token,
                meta={"hint": safe_hint},
            )
        )

    repo.log_activity(
        session,
        "credential.save",
        "integration",
        provider,
    )


def load_api_keys(session: Session) -> dict[str, str]:
    """Return decrypted keys; skip entries that cannot be decrypted."""
    out: dict[str, str] = {}

    rows = session.scalars(
        select(m.IntegrationCredential).where(
            m.IntegrationCredential.name == "api_key"
        )
    )

    for row in rows:
        try:
            out[row.provider] = secure_store.decrypt(
                row.encrypted_value
            )
        except secure_store.SecretStoreError:
            continue

    return out


def stored_hints(session: Session) -> dict[str, str]:
    """Return safe display hints, never decrypted API keys."""
    rows = session.scalars(
        select(m.IntegrationCredential).where(
            m.IntegrationCredential.name == "api_key"
        )
    )

    return {
        row.provider: (row.meta or {}).get("hint", "***")
        for row in rows
    }


def delete_api_key(session: Session, provider: str) -> None:
    """Delete stored credentials for a provider."""
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider")

    rows = session.scalars(
        select(m.IntegrationCredential).where(
            m.IntegrationCredential.provider == provider
        )
    )

    for row in rows:
        session.delete(row)

    repo.log_activity(
        session,
        "credential.delete",
        "integration",
        provider,
    )
