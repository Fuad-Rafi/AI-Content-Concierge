import os
import json
from typing import Any

import requests


def _require_api_key() -> str:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise ValueError("GROQ_API_KEY environment variable is not set")
    return api_key


def _require_gemini_api_key() -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise ValueError("GEMINI_API_KEY environment variable is not set")
    return api_key


def _get_api_url() -> str:
    return os.getenv("GROQ_API_URL", "https://api.groq.com/v1/chat/completions").strip()


def _get_summary_provider() -> str:
    provider = os.getenv("SUMMARY_LLM_PROVIDER", "").strip().lower()
    if provider in {"groq", "gemini"}:
        return provider

    if os.getenv("GEMINI_API_KEY", "").strip():
        return "gemini"

    return "groq"


def _extract_json_text(raw: str) -> str:
    value = (raw or "").strip()
    if value.startswith("```"):
        lines = value.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        value = "\n".join(lines).strip()
        if value.lower().startswith("json"):
            value = value[4:].strip()

    # Handle accidental wrappers around valid JSON (e.g., explanation + JSON block).
    start = value.find("{")
    end = value.rfind("}")
    if start != -1 and end != -1 and end > start:
        value = value[start:end + 1]

    return value


def _chat_json_groq(*, model: str, system_prompt: str, user_prompt: str, temperature: float) -> dict[str, Any]:
    api_key = _require_api_key()
    api_url = _get_api_url()

    response = requests.post(
        api_url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        },
        timeout=90,
    )
    response.raise_for_status()
    payload = response.json()

    content = (
        payload.get("choices", [{}])[0]
        .get("message", {})
        .get("content", "{}")
    )
    return json.loads(content or "{}")


def _chat_json_gemini(*, model: str, system_prompt: str, user_prompt: str, temperature: float) -> dict[str, Any]:
    api_key = _require_gemini_api_key()
    api_url = os.getenv(
        "GEMINI_API_URL",
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
    ).strip()

    if "{model}" in api_url:
        endpoint = api_url.format(model=model)
    elif "models/" in api_url and ":generateContent" in api_url:
        endpoint = api_url
    else:
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    response = requests.post(
        f"{endpoint}?key={api_key}",
        headers={"Content-Type": "application/json"},
        json={
            "system_instruction": {
                "parts": [{"text": system_prompt}]
            },
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": user_prompt}],
                }
            ],
            "generationConfig": {
                "temperature": temperature,
                "responseMimeType": "application/json",
            },
        },
        timeout=90,
    )
    response.raise_for_status()
    payload = response.json()

    content = (
        payload.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [{}])[0]
        .get("text", "{}")
    )
    return json.loads(_extract_json_text(content) or "{}")


def chat_json(*, model: str, system_prompt: str, user_prompt: str, temperature: float = 0.7) -> dict[str, Any]:
    provider = _get_summary_provider()
    if provider == "gemini":
        return _chat_json_gemini(
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
        )

    return _chat_json_groq(
        model=model,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        temperature=temperature,
    )
