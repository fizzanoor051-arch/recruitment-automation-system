"""Encrypted API-key storage in the database (IntegrationCredential). Plaintext is never persisted or logged."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import models as m
from backend import repositories as repo
from services import secure_store

PROVIDERS = ("gemini", "groq", "openrouter")


def mask(secret: str) -> str:
    return (secret[:4] + "..." + secret[-3:]) if len(secret) > 10 else "***"


def save_api_key(session: Session, provider: str, api_key: str) -> None:
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider")
    api_key = api_key.strip()
    if not api_key or " " in api_key:
        raise ValueError("API key looks invalid")
    token = secure_store.encrypt(api_key)          # raises SecretStoreError when SECRET_KEY is missing
    row = session.scalar(select(m.IntegrationCredential).where(m.IntegrationCredential.provider == provider,
                                                               m.IntegrationCredential.name == "api_key"))
    if row:
        row.encrypted_value, row.meta = token, {"hint": mask(api_key)}
    else:
        session.add(m.IntegrationCredential(provider=provider, name="api_key", encrypted_value=token, meta={"hint": mask(api_key)}))
    repo.log_activity(session, "credential.save", "integration", provider)


def load_api_keys(session: Session) -> dict[str, str]:
    """Decrypted keys by provider. Unreadable entries (e.g. SECRET_KEY changed) are skipped."""
    out: dict[str, str] = {}
    for row in session.scalars(select(m.IntegrationCredential).where(m.IntegrationCredential.name == "api_key")):
        try:
            out[row.provider] = secure_store.decrypt(row.encrypted_value)
        except secure_store.SecretStoreError:
            continue
    return out


def stored_hints(session: Session) -> dict[str, str]:
    return {r.provider: (r.meta or {}).get("hint", "***") for r in session.scalars(
        select(m.IntegrationCredential).where(m.IntegrationCredential.name == "api_key"))}


def delete_api_key(session: Session, provider: str) -> None:
    for row in session.scalars(select(m.IntegrationCredential).where(m.IntegrationCredential.provider == provider)):
        session.delete(row)
    repo.log_activity(session, "credential.delete", "integration", provider)
