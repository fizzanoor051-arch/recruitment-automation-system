"""Google Gemini (primary provider) via the public REST API."""
from __future__ import annotations

from integrations.ai_base import BaseAIClient


class GeminiClient(BaseAIClient):
    name = "gemini"

    def validate_key_format(self):
        ok, msg = super().validate_key_format()
        if ok and not self.api_key.startswith("AIza"):
            return False, "gemini: API key should start with 'AIza'"
        return ok, msg

    def _request_args(self, system: str, user: str, json_mode: bool) -> dict:
        return {
            "url": f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            "headers": {"Content-Type": "application/json", "x-goog-api-key": self.api_key},  # header, not URL: keeps key out of logs
            "json": {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": {"temperature": 0.3, **({"responseMimeType": "application/json"} if json_mode else {})},
            },
        }

    def _extract_text(self, data: dict) -> str:
        return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"]).strip()
