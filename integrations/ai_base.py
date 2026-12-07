"""Shared AI-provider client logic: HTTP, retries, timeouts, error classification."""
from __future__ import annotations

import time
from abc import ABC, abstractmethod

import requests

from config.logging_config import get_logger

log = get_logger(__name__)


class AIProviderError(Exception):
    """Generic provider failure (retryable / fall back to next provider)."""


class AIAuthError(AIProviderError):
    """Invalid/missing API key."""


class AINotConfiguredError(AIProviderError):
    """No API key configured for this provider."""


class BaseAIClient(ABC):
    name = "base"
    key_hint = ""

    def __init__(self, api_key: str, model: str, timeout: int = 60, max_retries: int = 3, sleep=time.sleep):
        self.api_key = (api_key or "").strip()
        self.model = model
        self.timeout = timeout
        self.max_retries = max(1, max_retries)
        self._sleep = sleep

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def validate_key_format(self) -> tuple[bool, str]:
        if not self.api_key:
            return False, f"{self.name}: API key is not set"
        if len(self.api_key) < 20 or " " in self.api_key:
            return False, f"{self.name}: API key looks malformed"
        return True, "ok"

    @abstractmethod
    def _request_args(self, system: str, user: str, json_mode: bool) -> dict: ...

    @abstractmethod
    def _extract_text(self, data: dict) -> str: ...

    def generate_json(self, system: str, user: str) -> str:
        """Return raw model text expected to be JSON (parsing/validation happens in services.ai_validation)."""
        if not self.configured:
            raise AINotConfiguredError(f"{self.name} API key is not configured")
        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                args = self._request_args(system, user, True)
                resp = requests.post(timeout=self.timeout, **args)
                if resp.status_code in (401, 403):
                    raise AIAuthError(f"{self.name}: API key rejected (HTTP {resp.status_code})")
                if resp.status_code == 429 or resp.status_code >= 500:
                    raise AIProviderError(f"{self.name}: temporary error HTTP {resp.status_code}")
                if resp.status_code >= 400:
                    raise _NonRetryable(f"{self.name}: request failed (HTTP {resp.status_code})")
                text = self._extract_text(resp.json())
                if not text:
                    raise AIProviderError(f"{self.name}: empty response")
                return text
            except AIAuthError:
                raise
            except _NonRetryable as exc:
                raise AIProviderError(str(exc)) from exc
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_exc = AIProviderError(f"{self.name}: network timeout/connection error")
                log.warning("%s attempt %d/%d network error: %s", self.name, attempt, self.max_retries, type(exc).__name__)
            except (AIProviderError, ValueError, KeyError, IndexError) as exc:
                last_exc = exc if isinstance(exc, AIProviderError) else AIProviderError(f"{self.name}: unexpected response format")
                log.warning("%s attempt %d/%d failed: %s", self.name, attempt, self.max_retries, last_exc)
            if attempt < self.max_retries:
                self._sleep(min(2 ** attempt, 8))
        raise last_exc or AIProviderError(f"{self.name}: failed")

    def test_connection(self) -> tuple[bool, str]:
        ok, msg = self.validate_key_format()
        if not ok:
            return False, msg
        try:
            old = self.max_retries
            self.max_retries = 1
            try:
                self.generate_json("Reply with JSON only.", 'Return exactly {"status": "ok"}')
            finally:
                self.max_retries = old
            return True, f"{self.name}: connection OK (model {self.model})"
        except AIAuthError as exc:
            return False, str(exc)
        except AIProviderError as exc:
            return False, str(exc)


class _NonRetryable(Exception):
    pass
