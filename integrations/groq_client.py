"""Groq (fallback provider) - OpenAI-compatible chat completions."""
from __future__ import annotations

from integrations.ai_base import BaseAIClient


class GroqClient(BaseAIClient):
    name = "groq"

    def validate_key_format(self):
        ok, msg = super().validate_key_format()
        if ok and not self.api_key.startswith("gsk_"):
            return False, "groq: API key should start with 'gsk_'"
        return ok, msg

    def _request_args(self, system: str, user: str, json_mode: bool) -> dict:
        payload = {"model": self.model, "temperature": 0.3,
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        return {"url": "https://api.groq.com/openai/v1/chat/completions",
                "headers": {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}, "json": payload}

    def _extract_text(self, data: dict) -> str:
        return data["choices"][0]["message"]["content"].strip()
