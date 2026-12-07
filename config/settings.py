"""Central application settings, loaded from environment variables (.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


@dataclass
class Settings:
    app_env: str = field(default_factory=lambda: os.getenv("APP_ENV", "development"))
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'data' / 'recruitment.db'}"))
    secret_key: str = field(default_factory=lambda: os.getenv("SECRET_KEY", ""))
    admin_password: str = field(default_factory=lambda: os.getenv("ADMIN_PASSWORD", ""))

    preferred_ai_provider: str = field(default_factory=lambda: os.getenv("PREFERRED_AI_PROVIDER", "gemini").lower())
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-1.5-flash"))
    groq_api_key: str = field(default_factory=lambda: os.getenv("GROQ_API_KEY", ""))
    groq_model: str = field(default_factory=lambda: os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"))
    openrouter_api_key: str = field(default_factory=lambda: os.getenv("OPENROUTER_API_KEY", ""))
    openrouter_model: str = field(default_factory=lambda: os.getenv("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct"))
    ai_timeout: int = field(default_factory=lambda: _int("AI_TIMEOUT_SECONDS", 60))
    ai_max_retries: int = field(default_factory=lambda: _int("AI_MAX_RETRIES", 3))

    gmail_credentials_file: str = field(default_factory=lambda: os.getenv("GMAIL_CREDENTIALS_FILE", "credentials.json"))
    gmail_token_file: str = field(default_factory=lambda: os.getenv("GMAIL_TOKEN_FILE", "data/gmail_token.json"))

    email_test_mode: bool = field(default_factory=lambda: _bool("EMAIL_TEST_MODE", True))
    email_test_address: str = field(default_factory=lambda: os.getenv("EMAIL_TEST_ADDRESS", ""))
    followup_wait_days: int = field(default_factory=lambda: _int("FOLLOWUP_WAIT_DAYS", 7))

    imap_host: str = field(default_factory=lambda: os.getenv("IMAP_HOST", "imap.gmail.com"))
    imap_user: str = field(default_factory=lambda: os.getenv("IMAP_USER", ""))
    imap_password: str = field(default_factory=lambda: os.getenv("IMAP_PASSWORD", ""))

    max_upload_mb: int = field(default_factory=lambda: _int("MAX_UPLOAD_MB", 10))
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))

    base_dir: Path = BASE_DIR

    @property
    def upload_dir(self) -> Path:
        p = BASE_DIR / "data" / "uploads"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def export_dir(self) -> Path:
        p = BASE_DIR / "data" / "exports"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def clients_dir(self) -> Path:
        p = BASE_DIR / "clients"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def logs_dir(self) -> Path:
        p = BASE_DIR / "logs"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def provider_key(self, provider: str) -> str:
        return {"gemini": self.gemini_api_key, "groq": self.groq_api_key,
                "openrouter": self.openrouter_api_key}.get(provider, "")

    def provider_model(self, provider: str) -> str:
        return {"gemini": self.gemini_model, "groq": self.groq_model,
                "openrouter": self.openrouter_model}.get(provider, "")


def get_settings() -> Settings:
    """Fresh settings each call so tests/UI changes to env are respected."""
    return Settings()
