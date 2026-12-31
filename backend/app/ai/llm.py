from __future__ import annotations

import json
import os
from typing import Any

import httpx

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

# llama-3.3-70b-versatile was shut down for developer-tier usage on
# 2026-08-16. GPT-OSS 120B is Groq's recommended replacement.
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

# Gemini 2.5 Flash stopped being available for new projects on 2026-12-01.
# Keep old local .env files working by transparently upgrading that legacy ID.
_configured_gemini_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
GEMINI_MODEL = (
    "gemini-3.5-flash-lite"
    if _configured_gemini_model == "gemini-2.5-flash"
    else _configured_gemini_model
)

TIMEOUT = httpx.Timeout(60.0, connect=10.0)


class LLMUnavailable(RuntimeError):
    pass


def _provider_error(response: httpx.Response) -> str:
    """Return a short provider error without exposing request headers or credentials."""
    try:
        payload = response.json()
        error = payload.get("error", payload)
        message = error.get("message") if isinstance(error, dict) else None
        code = error.get("code") if isinstance(error, dict) else None
        status = error.get("status") if isinstance(error, dict) else None
        detail = str(message or code or status or "request rejected")
    except (ValueError, AttributeError):
        detail = "request rejected"
    return f"HTTP {response.status_code}: {detail[:300]}"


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
            if response.is_error:
                raise RuntimeError(_provider_error(response))
            try:
                return response.json()["choices"][0]["message"]["content"]
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise RuntimeError("Groq returned an unexpected response format") from exc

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
            if response.is_error:
                raise RuntimeError(_provider_error(response))
            try:
                parts = response.json()["candidates"][0]["content"]["parts"]
                text = "".join(part.get("text", "") for part in parts)
                if not text:
                    raise RuntimeError("Gemini returned no text content")
                return text
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise RuntimeError("Gemini returned an unexpected response format") from exc

    async def generate_json(self, system: str, user: str) -> tuple[dict[str, Any], str]:
        errors: list[str] = []

        if self.groq_key:
            try:
                return json.loads(await self._groq(system, user)), "groq"
            except httpx.TimeoutException:
                errors.append("Groq: request timed out")
            except httpx.RequestError as exc:
                errors.append(f"Groq: network error ({type(exc).__name__})")
            except (json.JSONDecodeError, RuntimeError) as exc:
                errors.append(f"Groq: {exc}")

        if self.gemini_key:
            try:
                return json.loads(await self._gemini(system, user)), "gemini"
            except httpx.TimeoutException:
                errors.append("Gemini: request timed out")
            except httpx.RequestError as exc:
                errors.append(f"Gemini: network error ({type(exc).__name__})")
            except (json.JSONDecodeError, RuntimeError) as exc:
                errors.append(f"Gemini: {exc}")

        if not self.groq_key and not self.gemini_key:
            raise LLMUnavailable(
                "Configure GROQ_API_KEY or GEMINI_API_KEY in backend/.env."
            )

        raise LLMUnavailable(
            "All configured LLM providers failed. " + "; ".join(errors)
        )
