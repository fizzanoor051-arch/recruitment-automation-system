"""Encrypted credential storage (Fernet). Secrets are never written to the DB or logs in plaintext."""
from __future__ import annotations

from config.settings import get_settings


class SecretStoreError(Exception):
    pass


def _fernet():
    key = get_settings().secret_key
    if not key:
        raise SecretStoreError("SECRET_KEY is not set in .env; cannot store credentials securely.")
    try:
        from cryptography.fernet import Fernet
        return Fernet(key.encode())
    except ImportError as exc:
        raise SecretStoreError("The 'cryptography' package is required for credential storage.") from exc
    except ValueError as exc:
        raise SecretStoreError("SECRET_KEY is not a valid Fernet key.") from exc


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    from cryptography.fernet import InvalidToken
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise SecretStoreError("Stored credential could not be decrypted (SECRET_KEY changed?).") from exc
