"""OpenRouter (additional provider) - OpenAI-compatible chat completions."""
from __future__ import annotations

from integrations.ai_base import BaseAIClient


class OpenRouterClient(BaseAIClient):
    name = "openrouter"

    def _request_args(self, system: str, user: str, json_mode: bool) -> dict:
        payload = {"model": self.model, "temperature": 0.3,
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        return {"url": "https://openrouter.ai/api/v1/chat/completions",
                "headers": {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json",
                            "X-Title": "Recruitment Automation"}, "json": payload}

    def _extract_text(self, data: dict) -> str:
        return data["choices"][0]["message"]["content"].strip()
