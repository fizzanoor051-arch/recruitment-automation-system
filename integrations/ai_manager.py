"""Provider selection, fallback and structured-output handling."""
from __future__ import annotations

from dataclasses import dataclass

from config.logging_config import get_logger
from config.settings import Settings, get_settings
from integrations.ai_base import AIAuthError, AINotConfiguredError, AIProviderError, BaseAIClient
from integrations.gemini_client import GeminiClient
from integrations.groq_client import GroqClient
from integrations.openrouter_client import OpenRouterClient
from services.ai_validation import AIResponseError, parse_json_text

log = get_logger(__name__)
CLIENTS = {"gemini": GeminiClient, "groq": GroqClient, "openrouter": OpenRouterClient}
DEFAULT_ORDER = ["gemini", "groq", "openrouter"]   # primary -> fallback -> additional


class NoAIProviderError(Exception):
    """No provider is configured or all providers failed."""


@dataclass
class AIResult:
    data: dict
    provider: str
    raw: str


class AIManager:
    def __init__(self, settings: Settings | None = None, clients: dict[str, BaseAIClient] | None = None,
                 key_overrides: dict[str, str] | None = None):
        """key_overrides: keys loaded from the encrypted credential store; the .env value wins if both exist."""
        self.settings = settings or get_settings()
        s = self.settings
        ov = key_overrides or {}
        self.clients = clients or {n: cls(s.provider_key(n) or ov.get(n, ""), s.provider_model(n), s.ai_timeout, s.ai_max_retries)
                                   for n, cls in CLIENTS.items()}

    def order(self, preferred: str | None = None) -> list[str]:
        pref = (preferred or self.settings.preferred_ai_provider or "gemini").lower()
        base = [pref] + [p for p in DEFAULT_ORDER if p != pref] if pref in CLIENTS else list(DEFAULT_ORDER)
        return base

    def configured_providers(self) -> list[str]:
        return [n for n, c in self.clients.items() if c.configured]

    def test_all(self) -> dict[str, tuple[bool, str]]:
        return {n: (c.test_connection() if c.configured else (False, f"{n}: API key not configured")) for n, c in self.clients.items()}

    def generate_json(self, system: str, user: str, preferred: str | None = None) -> AIResult:
        errors: list[str] = []
        for name in self.order(preferred):
            client = self.clients.get(name)
            if client is None or not client.configured:
                continue
            try:
                raw = client.generate_json(system, user)
                data = parse_json_text(raw)
                log.info("AI provider used: %s", name)
                return AIResult(data=data, provider=name, raw=raw)
            except (AIProviderError, AIResponseError) as exc:
                log.warning("Provider %s failed: %s - trying next", name, exc)
                errors.append(str(exc))
        if not errors:
            raise NoAIProviderError("No AI provider is configured. Add GEMINI_API_KEY, GROQ_API_KEY or OPENROUTER_API_KEY in .env.")
        raise NoAIProviderError("All configured AI providers failed: " + " | ".join(errors))
