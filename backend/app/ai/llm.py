from __future__ import annotations

import json
import os
from typing import Any

import httpx

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
TIMEOUT = httpx.Timeout(45.0, connect=10.0)


class LLMUnavailable(RuntimeError):
    pass


class HybridLLM:
    """Groq-first LLM adapter with Gemini fallback. Credentials stay server-side."""

    def __init__(self) -> None:
        self.groq_key = os.getenv("GROQ_API_KEY")
        self.gemini_key = os.getenv("GEMINI_API_KEY")

    async def _groq(self, system: str, user: str) -> str:
        if not self.groq_key:
            raise LLMUnavailable("GROQ_API_KEY is not configured")
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            response = await client.post(
                GROQ_URL,
                headers={"Authorization": f"Bearer {self.groq_key}"},
                json={
                    "model": GROQ_MODEL,
                    "temperature": 0.1,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                },
            )
            response.raise_for_status()
            return response.json()["choices"][0]["message"]["content"]

    async def _gemini(self, system: str, user: str) -> str:
        if not self.gemini_key:
            raise LLMUnavailable("GEMINI_API_KEY is not configured")
        url = f"{GEMINI_BASE}/{GEMINI_MODEL}:generateContent"
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            response = await client.post(
                url,
                params={"key": self.gemini_key},
                json={
                    "systemInstruction": {"parts": [{"text": system}]},
                    "contents": [{"role": "user", "parts": [{"text": user}]}],
                    "generationConfig": {
                        "temperature": 0.1,
                        "responseMimeType": "application/json",
                    },
                },
            )
            response.raise_for_status()
            parts = response.json()["candidates"][0]["content"]["parts"]
            return "".join(part.get("text", "") for part in parts)

    async def generate_json(self, system: str, user: str) -> tuple[dict[str, Any], str]:
        errors: list[str] = []
        if self.groq_key:
            try:
                return json.loads(await self._groq(system, user)), "groq"
            except Exception as exc:
                errors.append(f"Groq: {type(exc).__name__}")
        if self.gemini_key:
            try:
                return json.loads(await self._gemini(system, user)), "gemini"
            except Exception as exc:
                errors.append(f"Gemini: {type(exc).__name__}")
        if not self.groq_key and not self.gemini_key:
            raise LLMUnavailable("Configure GROQ_API_KEY or GEMINI_API_KEY on the backend.")
        raise LLMUnavailable("All configured LLM providers failed: " + "; ".join(errors))
